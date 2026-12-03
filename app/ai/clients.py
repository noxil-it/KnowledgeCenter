"""Anbindung der KI-Dienste über HTTP: Embedding, Reranker, Antwort-KI.

Jeder Dienst ist optional. Ist keine Adresse eingetragen, gibt es den Client nicht, und die Suche
arbeitet ohne ihn.
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx

from app.config import Settings

log = logging.getLogger("kc.ai")
# Ein ausgeschalteter KI-Server soll die Suche nicht je Dienst die volle Zeitgrenze kosten: Kommt keine Verbindung
# zustande, läuft sie nach wenigen Sekunden ohne den Dienst weiter.
CONNECT_TIMEOUT_S = 5.0


def openai_base(base_url: str) -> str:
    """Adresse einer OpenAI-kompatiblen API: mit oder ohne "/v1" am Ende eingetragen, immer mit zurückgegeben."""
    base = base_url.rstrip("/")
    return base if base.endswith("/v1") else base + "/v1"


def extra_body(raw: str) -> dict:
    """Zusätzliche Felder der Anfrage aus LLM_EXTRA_BODY. Ein Tippfehler in .env darf den Start nicht verhindern:
    Was kein JSON-Objekt ist, wird gemeldet und übergangen (die Verwaltung prüft die Eingabe schon beim Speichern)."""
    if not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        parsed = None
    if not isinstance(parsed, dict):
        log.warning("LLM_EXTRA_BODY ist kein JSON-Objekt und wird nicht verwendet")
        return {}
    return parsed


def _auth(api_key: str) -> dict:
    return {"Authorization": f"Bearer {api_key}"} if api_key else {}


class EmbedClient:
    """Vektor einer Suchanfrage. Zwei Schnittstellen: Text Embeddings Inference und OpenAI-kompatibel."""

    def __init__(self, http: httpx.AsyncClient, base_url: str, api: str, model: str, api_key: str, timeout: float):
        self._http, self._api, self._model = http, api, model
        self._timeout = httpx.Timeout(timeout, connect=min(timeout, CONNECT_TIMEOUT_S))
        self._headers = _auth(api_key)
        self._url = f"{openai_base(base_url)}/embeddings" if api == "openai" else f"{base_url.rstrip('/')}/embed"
        self._lock = asyncio.Lock()

    async def embed_query(self, query: str) -> list[float]:
        """Text Embeddings Inference fasst Anfragen, die zusammen warten, zu einem Stapel zusammen, und bei
        8-Bit-Modellen hängt der Vektor davon ab, mit welchen anderen Texten er gerechnet wird. Gleichzeitige
        Suchen gehen deshalb nacheinander an den Dienst; einzeln ist der Vektor wiederholbar (wie beim Reranker)."""
        if self._api == "openai":
            response = await self._http.post(self._url, json={"input": [query], "model": self._model},
                                             headers=self._headers, timeout=self._timeout)
        else:
            async with self._lock:
                response = await self._http.post(self._url, json={"inputs": [query], "normalize": True, "truncate": True},
                                                 headers=self._headers, timeout=self._timeout)
        response.raise_for_status()
        data = response.json()
        return data["data"][0]["embedding"] if self._api == "openai" else data[0]


class RerankClient:
    """Reranking über Text Embeddings Inference."""

    def __init__(self, http: httpx.AsyncClient, base_url: str, timeout: float, api_key: str = ""):
        self._http, self._url = http, f"{base_url.rstrip('/')}/rerank"
        self._timeout = httpx.Timeout(timeout, connect=min(timeout, CONNECT_TIMEOUT_S))
        self._headers = _auth(api_key)
        self._lock = asyncio.Lock()

    async def rerank(self, query: str, texts: list[str]) -> list[float]:
        """Relevanz je Text (0 bis 1), in der Reihenfolge der Eingabe.

        Jeder Text geht einzeln und nacheinander an den Dienst. In einem gemeinsamen Stapel hängt der Score
        bei 8-Bit-Modellen davon ab, mit welchen anderen Texten ein Abschnitt zusammen gerechnet wird;
        einzeln ist er wiederholbar. Die Sperre hält gleichzeitige Suchen auseinander, sonst mischt der
        Dienst ihre Anfragen wieder zu Stapeln.
        """
        scores: list[float] = []
        async with self._lock:
            for candidate in texts:
                response = await self._http.post(
                    self._url, json={"query": query, "texts": [candidate], "truncate": True, "raw_scores": False},
                    headers=self._headers, timeout=self._timeout,
                )
                response.raise_for_status()
                scores.append(response.json()[0]["score"])
        return scores


@dataclass(frozen=True)
class Token:
    text: str


@dataclass(frozen=True)
class Usage:
    prompt_tokens: int | None
    completion_tokens: int | None


class LlmClient:
    """Gestreamte Antwort über eine OpenAI-kompatible API (lokal etwa llama.cpp, extern ein Anbieter)."""

    def __init__(self, http: httpx.AsyncClient, settings: Settings):
        self._http = http
        self._url = f"{openai_base(settings.llm_base_url)}/chat/completions"
        self._headers = _auth(settings.llm_api_key)
        self._payload = {
            "temperature": settings.llm_temperature, "max_tokens": settings.llm_max_tokens, "stream": True,
            "stream_options": {"include_usage": True},
        }
        if settings.llm_model:
            self._payload["model"] = settings.llm_model
        self._payload.update(extra_body(settings.llm_extra_body))
        # read gilt zwischen zwei Datenpaketen, also auch für die Verarbeitung der Eingabe vor dem ersten Wort
        self._timeout = httpx.Timeout(settings.llm_timeout_s, connect=10.0)

    async def stream_chat(self, messages: list[dict]) -> AsyncIterator[Token | Usage]:
        usage = Usage(None, None)
        async with self._http.stream("POST", self._url, json={**self._payload, "messages": messages},
                                     headers=self._headers, timeout=self._timeout) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                event = json.loads(data)
                if event.get("usage"):
                    usage = Usage(event["usage"].get("prompt_tokens"), event["usage"].get("completion_tokens"))
                for choice in event.get("choices") or []:
                    text = (choice.get("delta") or {}).get("content")
                    if text:
                        yield Token(text)
        yield usage


@dataclass
class AiClients:
    """Die verbundenen Dienste; None heißt: nicht eingetragen."""

    embed: EmbedClient | None = None
    rerank: RerankClient | None = None
    llm: LlmClient | None = None

    @classmethod
    def from_settings(cls, http: httpx.AsyncClient, settings: Settings) -> "AiClients":
        return cls(
            embed=EmbedClient(http, settings.embed_base_url, settings.embed_api, settings.embed_model,
                              settings.embed_api_key, settings.ai_timeout_s) if settings.embed_base_url else None,
            rerank=RerankClient(http, settings.rerank_base_url, settings.ai_timeout_s,
                                settings.rerank_api_key) if settings.rerank_base_url else None,
            llm=LlmClient(http, settings) if settings.llm_base_url else None,
        )
