"""Der Text, den Embedding-Modell und Reranker zu einem Abschnitt bekommen – in App und Indexer derselbe.

Vor dem Text stehen Ordner mit Dateiname und der Überschriftenpfad. Gescannte Formulare und Schreiben nennen im
Text oft nicht, was sie sind; das steht im Dateinamen. Zu wem oder zu welchem Vorgang ein Dokument gehört, steht
häufig nur im Ordner: Ohne ihn sind gleich aufgebaute Dokumente verschiedener Vorgänge nicht zu unterscheiden.
"""

# Stand des Eingabetexts für das Embedding. chunks.embed_v hält fest, mit welchem Stand der Vektor eines Abschnitts
# gerechnet wurde; 0 heißt: mit einem älteren Stand oder für einen anderen Ort. Solche Vektoren gelten weiter, bis der
# Indexer sie im Hintergrund ersetzt hat. Wer den Stand erhöht, legt den Index chunks_embed_stale_idx neu an
# (Bedingung „embed_v < Stand“, siehe Migration 0072).
EMBED_INPUT_VERSION = 1

# Ort eines Dokuments, wie er in der Quellenangabe steht: Ordner der Ablage, bei Microsoft 365 „Seite / Bibliothek /
# Ordner“, sonst Freigabe mit Ordner. Erwartet die Namen d (documents), s (sources) und f (folders, LEFT JOIN).
LOCATION_SQL = """CASE WHEN s.kind = 'upload' THEN COALESCE(f.name, s.name)
                        WHEN COALESCE(d.location, '') <> '' THEN d.location
                        WHEN position('/' in d.path) > 0 THEN s.name || '/' || regexp_replace(d.path, '/[^/]*$', '')
                        ELSE s.name END"""


def passage_input(location: str | None, filename: str, heading_path: str | None, text: str) -> str:
    name = f"{location}/{filename}" if location else filename
    head = name if not heading_path else f"{name}\n{heading_path}"
    return f"{head}\n\n{text}"
