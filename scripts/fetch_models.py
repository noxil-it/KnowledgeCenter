#!/usr/bin/env python3
"""Lädt die Modelle der lokalen KI von Hugging Face nach MODELS_DIR und prüft jede Datei.

Aufruf:
    scripts/fetch_models.py                 # Embedding und Reranker (zusammen rund 0,7 GB)
    scripts/fetch_models.py llm-4b          # Antwort-KI, klein: 2,5 GB Datei, rund 5 GB Arbeitsspeicher
    scripts/fetch_models.py llm-35b         # Antwort-KI, groß: 20,5 GB Datei, rund 21 GB Arbeitsspeicher
    scripts/fetch_models.py llm-30b         # das große Modell bis 0.84 (18,6 GB Datei)
    scripts/fetch_models.py rerank-large    # größerer Reranker, genauer und rund fünfmal langsamer
    scripts/fetch_models.py embed-full      # Embedding in voller Genauigkeit (2,1 GB), rund dreimal langsamer

MODELS_DIR kommt aus der Umgebung, sonst ./models.

Jedes Modell ist auf einen Commit des Hugging-Face-Repos gepinnt. Große Dateien
werden gegen ihre SHA-256 (LFS-OID) geprüft, kleine gegen ihre Git-Blob-ID.
Abgebrochene Downloads werden fortgesetzt. Nur Standardbibliothek, läuft mit dem
python3 des Hosts. Externe Verbindung: ausschließlich huggingface.co (und dessen CDN).
"""

import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

HF = "https://huggingface.co"
MODELS_DIR = Path(os.environ.get("MODELS_DIR", "models"))
HEADERS = {"User-Agent": "knowledgecenter-fetch-models"}

# Tokenizer, Pooling und Einstellungen von bge-m3, ohne Gewichte
BGE_M3_FILES = [
    "config.json",
    "config_sentence_transformers.json",
    "modules.json",
    "sentence_bert_config.json",
    "1_Pooling/config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "sentencepiece.bpe.model",
]

SETS = {
    "llm-4b": {
        "optional": True,
        "repo": "Qwen/Qwen3-4B-GGUF",
        "rev": "bc640142c66e1fdd12af0bd68f40445458f3869b",
        "dest": ".",
        "files": ["Qwen3-4B-Q4_K_M.gguf"],
    },
    # Großes Modell ab 0.85: liest die Quellen genauer als Qwen3-30B und ist nicht langsamer.
    "llm-35b": {
        "optional": True,
        "repo": "ggml-org/Qwen3.6-35B-A3B-GGUF",
        "rev": "52f9f9b8052fb9c8b69bba4a95eda0f319ac3d2a",
        "dest": ".",
        "files": ["Qwen3.6-35B-A3B-Q4_K_M.gguf"],
    },
    # Großes Modell bis 0.84; bleibt ladbar für Installationen, die dabei bleiben.
    "llm-30b": {
        "optional": True,
        "repo": "Qwen/Qwen3-30B-A3B-GGUF",
        "rev": "e4d4bafdfb96a411a163846265362aceb0b9c63a",
        "dest": ".",
        "files": ["Qwen3-30B-A3B-Q4_K_M.gguf"],
    },
    # Embedding: bge-m3 als 8-Bit-ONNX. Tokenizer und Pooling kommen aus dem Repo des Modells, die
    # 8-Bit-Gewichte aus einem zweiten Repo ("extra"); TEI erwartet sie unter onnx/model.onnx.
    "embed": {
        "repo": "BAAI/bge-m3",
        "rev": "5617a9f61b028005a4858fdac845db406aefb181",
        "dest": "tei/bge-m3-int8",
        "files": BGE_M3_FILES,
        "extra": [{
            "repo": "Xenova/bge-m3",
            "rev": "4de13258303883538bd53b696b452bf8099f0858",
            "files": [("onnx/model_int8.onnx", "onnx/model.onnx")],
        }],
    },
    # Dasselbe Modell in voller Genauigkeit (bis 0.59 die Vorgabe): EMBED_MODEL=bge-m3.
    "embed-full": {
        "optional": True,
        "repo": "BAAI/bge-m3",
        "rev": "5617a9f61b028005a4858fdac845db406aefb181",
        "dest": "tei/bge-m3",
        "files": [*BGE_M3_FILES, "onnx/model.onnx", "onnx/model.onnx_data", "onnx/Constant_7_attr__value"],
    },
    # Reranker: kleines mehrsprachiges Modell als 8-Bit-ONNX.
    # TEI erwartet die ONNX-Datei unter onnx/model.onnx, deshalb wird sie beim Laden umbenannt.
    "rerank": {
        "repo": "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1",
        "rev": "1427fd652930e4ba29e8149678df786c240d8825",
        "dest": "tei/mmarco-mMiniLMv2-L12-H384-v1-int8",
        "files": [
            "config.json",
            "tokenizer.json",
            "tokenizer_config.json",
            "special_tokens_map.json",
            "sentencepiece.bpe.model",
            ("onnx/model_quint8_avx2.onnx", "onnx/model.onnx"),
        ],
    },
    # Variante mit mehr Qualität und längerer Wartezeit: bge-reranker-v2-m3 als 8-Bit-ONNX.
    "rerank-large": {
        "optional": True,
        "repo": "onnx-community/bge-reranker-v2-m3-ONNX",
        "rev": "6f5ff65298512715a1e669753bc754d2bc8f367b",
        "dest": "tei/bge-reranker-v2-m3-int8",
        "files": [
            "config.json",
            "tokenizer.json",
            "tokenizer_config.json",
            "special_tokens_map.json",
            ("onnx/model_int8.onnx", "onnx/model.onnx"),
        ],
    },
}


def open_url(url: str, extra_headers: dict | None = None):
    request = urllib.request.Request(url, headers={**HEADERS, **(extra_headers or {})})
    return urllib.request.urlopen(request, timeout=60)


def repo_tree(repo: str, rev: str) -> dict:
    """Pfad -> Eintrag (size, oid, ggf. lfs.oid) für alle Dateien des Commits."""
    with open_url(f"{HF}/api/models/{repo}/tree/{rev}?recursive=true") as response:
        return {entry["path"]: entry for entry in json.load(response) if entry["type"] == "file"}


def expected_digest(entry: dict) -> tuple[str, str]:
    if entry.get("lfs"):
        return "sha256", entry["lfs"]["oid"]
    return "git-blob", entry["oid"]


def file_digest(path: Path, kind: str) -> str:
    size = path.stat().st_size
    digest = hashlib.sha256() if kind == "sha256" else hashlib.sha1(b"blob %d\0" % size)
    with path.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, dest: Path, size: int) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    have = dest.stat().st_size if dest.exists() else 0
    if have >= size:  # vollständig, aber falsche Prüfsumme: neu laden
        have = 0
    headers = {"Range": f"bytes={have}-"} if have else {}
    with open_url(url, headers) as response:
        resumed = have > 0 and response.status == 206
        done = have if resumed else 0
        next_report = done + size // 10
        with dest.open("ab" if resumed else "wb") as handle:
            while chunk := response.read(1 << 20):
                handle.write(chunk)
                done += len(chunk)
                if size > (200 << 20) and done >= next_report:
                    print(f"    {done / size:4.0%}", flush=True)
                    next_report += size // 10


def fetch_set(name: str) -> dict[str, str]:
    spec = SETS[name]
    sha256_sums = {}
    for part in (spec, *spec.get("extra", [])):  # ein Modellsatz kann Dateien aus mehreren Repos zusammenführen
        tree = repo_tree(part["repo"], part["rev"])
        for item in part["files"]:
            rel, target = item if isinstance(item, tuple) else (item, item)  # (Quelle im Repo, Zielname)
            entry = tree[rel]
            kind, expected = expected_digest(entry)
            dest = MODELS_DIR / spec["dest"] / target
            label = str(dest.relative_to(MODELS_DIR))
            present = dest.exists() and dest.stat().st_size == entry["size"] and file_digest(dest, kind) == expected
            if present:
                print(f"  ok (vorhanden)  {label}")
            else:
                print(f"  lade            {label}  ({entry['size'] / 2**20:.0f} MiB)", flush=True)
                download(f"{HF}/{part['repo']}/resolve/{part['rev']}/{rel}", dest, entry["size"])
                actual = file_digest(dest, kind)
                if actual != expected:
                    raise SystemExit(f"PRÜFSUMME FALSCH: {label}\n  erwartet {expected}\n  erhalten {actual}")
                print(f"  ok (geprüft)    {label}")
            if kind == "sha256":
                sha256_sums[label] = expected
    return sha256_sums


def update_sums_file(new_sums: dict[str, str]) -> None:
    sums_file = MODELS_DIR / "SHA256SUMS"
    sums = {}
    if sums_file.exists():
        for line in sums_file.read_text().splitlines():
            digest, _, path = line.partition("  ")
            if path:
                sums[path] = digest
    sums.update(new_sums)
    sums_file.write_text("".join(f"{digest}  {path}\n" for path, digest in sorted(sums.items())))


def main() -> None:
    names = sys.argv[1:] or [name for name, spec in SETS.items() if not spec.get("optional")]
    unknown = [n for n in names if n not in SETS]
    if unknown:
        raise SystemExit(f"Unbekannt: {', '.join(unknown)}. Möglich: {', '.join(SETS)}")
    for name in names:
        spec = SETS[name]
        print(f"{name}: " + ", ".join(f"{part['repo']} @ {part['rev'][:12]}" for part in (spec, *spec.get("extra", []))))
        update_sums_file(fetch_set(name))
    print(f"Fertig. Prüfsummen: {MODELS_DIR / 'SHA256SUMS'}")


if __name__ == "__main__":
    main()
