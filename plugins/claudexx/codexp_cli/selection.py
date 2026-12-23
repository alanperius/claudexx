"""Initial, verbatim context selection from verified conversation rows."""

from collections import Counter
from functools import lru_cache
import hashlib
import time

# Signals are ranking hints. They never decide what is kept in the archive.
SIGNALS = (
    (5, ("decis", "decid", "escolh", "justific", "reason", "chose", "prefer")),
    (5, ("requisit", "restri", "corrig", "corre", "must", "required", "constraint", "preserv")),
    (4, ("alternativ", "descart", "abandon", "trade-off", "rejeit", "reject")),
    (3, ("test", "valid", "regress", "isolament", "verific")),
    (3, ("pend", "próxim", "pr\\u00f3xim", "next step", "blocked", "bloque", "falh", "failed", "error", "conclu")),
)
BASE = {"user": 10, "assistant": 2, "summary": 11, "tool": 0}
ROLE_ORDER = ("user", "assistant", "summary", "tool")
ANCHOR_ROLES = ("assistant", "summary")


def descriptors(db, after):
    return db.execute(
        """SELECT seq,role,lane,digest,substr(body,1,3072) AS preview
           FROM records WHERE lane != 'other' AND seq > ? ORDER BY seq""", (after,))


def ranking(role, preview):
    base = BASE.get(role, 0)
    if role == "user" and len(preview) < 112:
        base = 1
    lower = preview.lower()
    return base + sum(weight for weight, words in SIGNALS if any(word in lower for word in words))


def plan(db, after, seen, fingerprints, bands):
    # Reuse scores for repeated previews within this selection only.
    rank_preview = lru_cache(maxsize=64)(ranking)
    eligible = []
    user = []
    assistant = []
    for row in descriptors(db, after):
        seq, role, fingerprint = row["seq"], row["role"], row["digest"]
        if seq in seen or fingerprint in fingerprints or role not in BASE:
            continue
        score = rank_preview(role, row["preview"])
        eligible.append((seq, role, score))
        if role == "user":
            user.append(seq)
        if role in ANCHOR_ROLES:
            assistant.append(seq)
    mandatory = list(dict.fromkeys(user[:2] + user[-4:] + assistant[-4:]))
    omitted = set(mandatory)
    ranked = [{role: [] for role in ROLE_ORDER} for _ in range(bands)]
    total = max(1, len(eligible))
    for index, (seq, role, score) in enumerate(eligible):
        if seq not in omitted and score >= (6 if role == "tool" else 7):
            band = index * bands // total
            ranked[band][role].append((score, seq))
    for band in ranked:
        for bucket in band.values():
            bucket.sort(reverse=True)
    return mandatory, ranked, len(eligible)


def ordered(mandatory, ranked):
    yield from mandatory
    # Round-robin traverses evidence-rich parts of the whole conversation.
    # Reverse band order gives the newest segment first chance at each round.
    iterators = [iter(band[role]) for role in ROLE_ORDER for band in reversed(ranked) if band[role]]
    while iterators:
        continuation = []
        for batch in iterators:
            candidate = next(batch, None)
            if candidate is not None:
                yield candidate[1]
                continuation.append(batch)
        iterators = continuation


def choose(db, budget, seen, *, after=0, fingerprints=(), render, body_text, metrics=None):
    if budget <= 0:
        return "", [], 0
    delivered = set(fingerprints)
    mandatory, ranked, available = plan(db, after, seen, delivered, 12 if budget >= 50_000 else 6)
    body_signatures = set()
    chosen = {}
    counts = Counter()
    dedup_time = 0
    token_time = 0
    amount = 0
    width = max(300, min(5_000, budget // 12))
    limits = {"user": width, "assistant": width, "summary": min(width, 2_500), "tool": min(width, 900)}
    role_budget = {"summary": int(budget * 0.18), "tool": int(budget * 0.07)}
    role_used = Counter()
    for seq in ordered(mandatory, ranked):
        if budget - amount < 200:
            break
        row = db.execute("SELECT * FROM records WHERE seq=?", (seq,)).fetchone()
        if row is None:
            continue
        role = row["role"]
        allowed = min(budget - amount, role_budget.get(role, budget) - role_used[role])
        if allowed < 200:
            continue
        step = time.perf_counter_ns()
        digest = row["digest"]
        if digest in delivered:
            dedup_time += time.perf_counter_ns() - step
            continue
        body = body_text(row)
        signature = hashlib.blake2b(body.encode("utf-8"), digest_size=16).digest()
        if signature in body_signatures:
            counts["context_duplicate_text"] += 1
            dedup_time += time.perf_counter_ns() - step
            continue
        dedup_time += time.perf_counter_ns() - step
        limit = limits[role]
        excerpt = render(row, size=limit, tail=True, value=body)
        step = time.perf_counter_ns()
        cost = len(excerpt.encode("utf-8")) + 16
        if cost > allowed and allowed >= 400:
            limit = min(limit, (allowed - 120) // 4)
            excerpt = render(row, size=limit, tail=True, value=body)
            cost = len(excerpt.encode("utf-8")) + 16
        token_time += time.perf_counter_ns() - step
        if cost > allowed:
            continue
        amount += cost
        role_used[role] += cost
        chosen[seq] = excerpt
        delivered.add(digest)
        body_signatures.add(signature)
        counts["context_truncated"] += len(body) > limit
    if metrics:
        metrics.add_time("Context deduplication", dedup_time)
        metrics.add_time("Token estimation", token_time)
        metrics.counts.update(counts)
        metrics.counts["context_records_eligible"] = available
        metrics.counts["context_candidates"] = len(mandatory) + sum(
            len(bucket) for band in ranked for bucket in band.values())
        metrics.counts["context_input_budget_bytes"] = budget
        metrics.counts["context_input_used_bytes"] = amount
    numbers = sorted(chosen)
    return "\n\n".join(chosen[seq] for seq in numbers), numbers, amount
