"""Local evidence retrieval and rendering, independent of the archive engine."""

from dataclasses import dataclass
import hashlib
import heapq
from itertools import islice
import re
import unicodedata


@dataclass(frozen=True)
class Hit:
    seq: int
    score: int
    position: int = 0


def fold(value):
    return unicodedata.normalize("NFC", value).casefold()


def normalize_terms(phrases, words):
    return tuple(dict.fromkeys(fold(term.strip()) for term in [
        *phrases, *(word for expression in words for word in expression.split())
    ] if term.strip()))


def find(rows, *, terms=(), file=None, any_term=False, rank=False, limit=21, skip=0, text):
    """Return one bounded page. Each candidate body is decoded at most once."""
    if not terms and not file:
        return [Hit(row["seq"], 0) for row in islice(rows, skip, skip+limit)]
    target = fold(file) if file else None

    def matches():
        seen = set()
        for row in rows:
            body = text(row)
            value = fold(body)
            positions = [value.find(term) for term in terms]
            positive = [position for position in positions if position >= 0]
            if terms and (not positive if any_term else len(positive) != len(terms)):
                continue
            if target and target not in fold(row["paths"]) and target not in value:
                continue
            fingerprint = (row["role"], hashlib.blake2b(value.encode("utf-8"), digest_size=16).digest())
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            score = 20 * len(positive) + (5 if row["role"] == "user" else 0)
            if positive and len(positive) == len(terms) and len(positive) > 1:
                score += max(0, 10 - (max(positive) - min(positive)) // 50)
            if target and target in fold(row["paths"]):
                score += 12
            position = min(positive, default=max(0, value.find(target)) if target else 0)
            # Convert offsets only if case folding or NFC changed the string length.
            # Most data are ASCII. For non-ASCII, a literal case-insensitive match
            # gives an original-string offset when that equivalence is available.
            if position and len(body) != len(value):
                original = next((term for term in terms if value.find(term) == position), target)
                original_match = re.search(re.escape(original), body, re.I) if original else None
                if original_match:
                    position = original_match.start()
            yield Hit(row["seq"], score, position)

    if rank:
        return heapq.nsmallest(skip + limit, matches(), key=lambda hit: (-hit.score, -hit.seq))[skip:]
    return list(islice(matches(), skip, skip+limit))


def group(hits, radius, lower, upper):
    """Merge overlapping ranges so a supporting message is rendered once."""
    groups = []
    for hit in sorted(hits,key=lambda item:item.seq):
        left = max(lower, hit.seq - radius)
        right = hit.seq + radius if upper is None else min(upper,hit.seq + radius)
        if groups and left <= groups[-1][1] + 1:
            groups[-1][1] = max(right,groups[-1][1])
            groups[-1][2].append(hit.seq)
        else:
            groups.append([left,right,[hit.seq]])
    return groups
