"""Initial, verbatim context selection from verified conversation rows."""

from collections import Counter
from functools import lru_cache
import hashlib
from itertools import chain
import json
import re
import unicodedata
import time

from . import continuity

# Signals are ranking hints. They never decide what is kept in the archive.
SIGNALS = (
    (10, ("prefer", "prefiro", "suggest", "sugiro", '"error": true', "replace ", "let's drop ", "abandonar ", "we will abandon ", "goal:", "objetivo:",
          "next step:", "próximo passo:", "rejected:", "rejeitado:", "discarded:", "restrição:",
          "constraint:", "failed", "error:", "falhou", "erro:", "traceback", "decision:", "decisão:")),
    (5, ("decis", "decid", "escolh", "justific", "reason", "chose", "prefer")),
    (5, ("requisit", "restri", "corrig", "corre", "must", "required", "constraint", "preserv")),
    (4, ("alternativ", "descart", "abandon", "trade-off", "rejeit", "reject")),
    (3, ("test", "valid", "regress", "isolament", "verific")),
    (3, ("pend", "próxim", "pr\\u00f3xim", "next step", "blocked", "bloque", "falh", "failed", "error", "conclu")),
)
USER_SIGNALS = ("descartado:", "we decided to use ", "decidimos usar ",
                "i confirm we will use ", "confirmo o uso de ")
BASE = {"user": 10, "assistant": 2, "summary": 11, "tool": 0}
ROLE_ORDER = ("user", "assistant", "summary", "tool")
ANCHOR_ROLES = ("assistant", "summary")


def descriptors(db, after):
    return db.execute(
        """SELECT seq,role,lane,digest,substr(body,1,3072) AS preview
           FROM records WHERE lane != 'other' AND seq > ? ORDER BY seq""", (after,))


# The archive serializes non-ASCII text as JSON escapes. The preview may
# end mid-token, so never parse it as a complete record. Only fold accents
# needed for the Portuguese labels, leaving literal backslash escapes alone.
# Match a backslash first so plain text can be skipped, then exclude pairs.
LABEL_ESCAPE = re.compile(r"\\(?<!\\\\)u(00[ce][37]|00[df]3|030[13]|0327)")


def ranking(role, preview):
    base = BASE.get(role, 0)
    if role == "user" and len(preview) < 112:
        base = 1
    lower = preview.lower()
    if "\\u0" in lower and ("restri" in lower or "decis" in lower or "pr" in lower):
        lower = LABEL_ESCAPE.sub(lambda match: chr(int(match[1], 16)).lower(), lower)
    if not lower.isascii():
        lower = unicodedata.normalize("NFC", lower)
    return base + sum(weight for weight, words in SIGNALS
                      if any(word in lower for word in words)
                      or (role == "user" and weight == 10 and any(word in lower for word in USER_SIGNALS)))


def short_heading(preview):
    # Only complete, short, single-block user rows below the normal threshold.
    if len(preview) >= 112 or not any(word in preview.lower() for word in ("project", "projeto", "task", "tarefa")):
        return False
    try:
        blocks = json.loads(preview)["blocks"]
        return len(blocks) == 1 and blocks[0]["kind"] == "text" and continuity.section_boundary(blocks[0]["text"])
    except (ValueError, KeyError, TypeError, AttributeError):
        return False


def plan(db, after, seen, fingerprints, bands):
    # Reuse scores for repeated previews within this selection only.
    rank_preview = lru_cache(maxsize=64)(ranking)
    eligible = []
    headings = []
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
            if score < 7 and short_heading(row["preview"]):
                headings.append(seq)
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
    return mandatory, ranked, len(eligible), [n for n in headings if n not in omitted]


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


FAILURE = re.compile(r"(?i)\b(?:error|failed|failures?|traceback|exception|assertionerror|falha|erro)\b")


def compact_output(text, size):
    """Quote actual lines, without interpreting a log as a successful build."""
    if len(text) <= size:
        return text
    # Keep both ends. Include middle diagnostics even inside repeated installer output.
    candidates = []
    end = len(text) - size // 4
    for match in FAILURE.finditer(text, size // 5, end):
        pos = match.start()
        first = text.rfind("\n", max(0, pos - 80), pos) + 1
        first = max(pos - 80, first)
        stop = text.find("\n", match.end(), min(end, pos + 120))
        line = text[first:stop if stop >= 0 else pos + 120].strip()
        if line and line not in candidates:
            candidates.append(line)
        if len(candidates) >= 4:
            break
    if not candidates:
        return text
    gap = "\n[… historical excerpts …]\n"
    section = "\n".join(candidates)[:size // 2]
    room = (size - len(section) - 2 * len(gap)) // 2
    if room < 32:
        return text
    return gap.join((text[:room], section, text[-room:]))


def choose(db, budget, seen, *, after=0, fingerprints=(), render, body_text, metrics=None):
    if budget <= 0:
        return "", [], 0
    delivered = set(fingerprints)
    mandatory, ranked, available, headings = plan(db, after, seen, delivered, 12 if budget >= 50_000 else 6)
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
    # Spend only remaining bytes on nearby scope cues. Presentation stays chronological.
    for seq in chain(ordered(mandatory, ranked), reversed(headings)):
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
        # Identical human statements and short results can be independent events.
        # Compress only long, repeated output in the selected view.
        signature = ((role, hashlib.blake2b(body.encode("utf-8"), digest_size=16).digest())
                     if role in {"tool", "assistant"} and len(body) > 2048 else (role, seq))
        if signature in body_signatures:
            counts["context_duplicate_text"] += 1
            dedup_time += time.perf_counter_ns() - step
            continue
        dedup_time += time.perf_counter_ns() - step
        limit = limits[role]
        if role == "tool" and len(body) > limit:
            limit = min(limit, max(200, allowed - 112))
            body = compact_output(body, limit)
        elif role == "assistant" and len(body) > limit:
            # Compact generated runs only. All omitted text remains in the archive.
            body = re.sub(r"(?m)^(?P<line>[+ -][^\n]{4,200}\n)(?P=line){4,}",
                          r"\g<line>[identical lines omitted]\n", body)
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
        metrics.counts["context_candidates"] = len(mandatory) + len(headings) + sum(
            len(bucket) for band in ranked for bucket in band.values())
        metrics.counts["context_input_budget_bytes"] = budget
        metrics.counts["context_input_used_bytes"] = amount
    numbers = sorted(chosen)
    return "\n\n".join(chosen[seq] for seq in numbers), numbers, amount
