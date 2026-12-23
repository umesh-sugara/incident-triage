"""Keyword search (BM25): counts shared words. A rare word counts more than a common one, a repeated
word counts a little more each time, and a long document gets no advantage from its length."""

import math
from collections import Counter

from triage.score import roots

REPEATS, LENGTH = 1.5, 0.75  # the usual BM25 values, k1 and b


def search(query: str, documents: dict[str, str], top: int = 3) -> list[str]:
    """The IDs of the best documents, best first. One that shares no word is never returned."""
    counts = {id: Counter(roots(text)) for id, text in documents.items()}
    average = sum(c.total() for c in counts.values()) / len(counts) if counts else 0
    points = dict.fromkeys(counts, 0.0)
    for word in set(roots(query)):
        having = [id for id in counts if word in counts[id]]
        rare = math.log(1 + (len(counts) - len(having) + 0.5) / (len(having) + 0.5))
        for id in having:
            times, size = counts[id][word], counts[id].total() / average
            points[id] += rare * times * (REPEATS + 1) / (times + REPEATS * (1 - LENGTH + LENGTH * size))
    found = [id for id in points if points[id]]
    return sorted(found, key=lambda id: (-round(points[id], 9), id))[:top]
