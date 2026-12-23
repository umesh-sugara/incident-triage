"""Vector search: finds documents by meaning. An embedding model turns every text into a long list of
numbers (a vector), and texts with a similar meaning get similar numbers. There are only a few dozen
documents, so they are compared one by one and no vector database is needed."""

from functools import lru_cache
from math import hypot, sumprod

from triage.llm import Embed, Reply


def search(query: str, documents: dict[str, str], embed: Embed, model: str, timeout_s: float,
           top: int = 3) -> tuple[list[str], Reply | None]:
    """The IDs of the best documents, best first, and the reply of the embedding model to the query.
    The vectors of the documents are asked for once per program, so they belong to no incident and
    their price (about $0.002) is not in the reply."""
    if not documents:
        return [], None
    known = _vectors(embed, model, timeout_s, tuple(documents.values()))
    reply = embed(model, [f"task: search result | query: {query}"], timeout_s)
    [wanted] = reply.message["vectors"]
    closeness = {id: _cosine(wanted, vector) for id, vector in zip(documents, known)}
    return sorted(closeness, key=lambda id: (-round(closeness[id], 9), id))[:top], reply


def _cosine(a: list[float], b: list[float]) -> float:
    """1 for the same direction, which means the same meaning, whatever the length of the texts."""
    return sumprod(a, b) / (hypot(*a) * hypot(*b) or 1)


@lru_cache(maxsize=8)
def _vectors(embed: Embed, model: str, timeout_s: float, texts: tuple[str, ...]) -> list[list[float]]:
    """Kept while the program runs, and asked for again only if a document changed. A failure is not
    remembered. Searches that start together may each ask: that is cheaper than a lock, which would
    make every search wait for a slow provider."""
    return embed(model, [f"title: none | text: {t}" for t in texts], timeout_s).message["vectors"]
