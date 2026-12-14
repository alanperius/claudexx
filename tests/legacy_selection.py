"""Prior context picker retained for memory-only comparison."""
from codexp_cli.progress import CLOCK
from codexp_cli import history as h

def sample(db, budget, seen, after=0, *, progress=None, fingerprints=()):
    """Pick verbatim evidence across the conversation. Limits apply only to model input."""
    active = f"lane != 'other' AND seq > {int(after)}"
    user = " AND role = 'user'"
    sections = [
        db.execute(f"SELECT seq FROM records WHERE {active}{user} ORDER BY seq LIMIT 8").fetchall(),
        db.execute(f"SELECT seq FROM records WHERE {active}{user} ORDER BY seq DESC LIMIT 20").fetchall(),
        db.execute(f"SELECT seq FROM records WHERE {active} AND role = 'summary' ORDER BY seq DESC LIMIT 10").fetchall(),
        db.execute(f"SELECT seq FROM records WHERE {active} AND role = 'assistant' ORDER BY seq DESC LIMIT 16").fetchall(),
        db.execute(f"""SELECT seq FROM records WHERE {active} AND role IN ('user','assistant')
                       AND (lower(body) LIKE '%decid%' OR lower(body) LIKE '%restri%'
                            OR lower(body) LIKE '%descart%' OR lower(body) LIKE '%corre%'
                            OR lower(body) LIKE '%requisit%')
                       ORDER BY seq DESC LIMIT 16""").fetchall(),
    ]
    first, last = db.execute(f"SELECT min(seq),max(seq) FROM records WHERE {active}").fetchone()
    if first is None:
        return "", [], 0
    for fraction in (0.25, 0.50, 0.75):
        position = int(first + (last - first) * fraction)
        sections.append(db.execute(
            f"SELECT seq FROM records WHERE {active} AND seq >= ? AND role IN ('user','assistant','summary') ORDER BY seq LIMIT 12",
            (position,)).fetchall())
    candidates = []
    for index in range(max(map(len, sections))):
        candidates.extend(section[index][0] for section in sections if index < len(section))
    width = max(350, min(5_500, budget // 12))
    chosen = {}
    inspected = set(seen)
    delivered = set(fingerprints)
    amount = 0
    dedup_time = 0
    token_time = 0
    for seq in candidates:
        step = CLOCK()
        if seq in inspected:
            dedup_time += CLOCK() - step
            continue
        inspected.add(seq)
        dedup_time += CLOCK() - step
        row = db.execute("SELECT * FROM records WHERE seq=?", (seq,)).fetchone()
        step = CLOCK()
        repeated = row["digest"] in delivered
        dedup_time += CLOCK() - step
        if repeated:
            continue
        excerpt = h.format_row(row, size=min(width, 1_000) if row["role"] == "tool" else width)
        step = CLOCK()
        cost = len(excerpt.encode("utf-8")) + 16
        token_time += CLOCK() - step
        if amount + cost > budget:
            if budget - amount < 200:
                break
            continue
        chosen[seq] = excerpt
        delivered.add(row["digest"])
        amount += cost
    if progress:
        progress.add_time("Context deduplication", dedup_time)
        progress.add_time("Token estimation", token_time)
    return "\n\n".join(chosen[key] for key in sorted(chosen)), sorted(chosen), amount
