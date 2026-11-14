from app.search.hybrid import ChunkRow

SYSTEM_PROMPT = """\
Du bist der Wissensassistent des KnowledgeCenter. Antworte auf Deutsch, sachlich und knapp.
Nutze ausschließlich die nummerierten Quellen unten. Erfinde nichts.
Belege jede Aussage mit der Quellennummer in eckigen Klammern, z. B. [1] oder [2][3].
Wenn die Quellen die Frage nicht beantworten, sage das in einem Satz und nenne,
welche Quelle am nächsten dran ist.
Gib keine Inhalte wieder, die nicht in den Quellen stehen."""


def format_source(number: int, chunk: ChunkRow) -> str:
    """[1] Titel: Datei.pdf | Pfad: IT/Handbücher | Seite 4 | Abschnitt: Kapitel 2 > Netzlaufwerke"""
    parts = [f"Titel: {chunk.filename}"]
    if chunk.location:
        parts.append(f"Pfad: {chunk.location}")
    if chunk.page is not None:
        parts.append(f"Seite {chunk.page}")
    if chunk.heading_path:
        parts.append(f"Abschnitt: {chunk.heading_path}")
    return f"[{number}] " + " | ".join(parts) + "\n" + chunk.text


def build_messages(question: str, chunks: list[ChunkRow]) -> list[dict]:
    """Der feste Systemprompt steht vorn, damit der Dienst ihn zwischen Anfragen wiederverwenden kann."""
    sources = "\n\n".join(format_source(n, chunk) for n, chunk in enumerate(chunks, start=1))
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Quellen:\n\n{sources}\n\nFrage: {question}"},
    ]
