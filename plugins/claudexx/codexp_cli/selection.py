"""Initial, verbatim context selection from verified conversation rows."""

from collections import Counter
from functools import lru_cache
import hashlib
from itertools import chain
import json
import re
import unicodedata
import time

from . import continuity, history, provenance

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
# "local" includes commands and client output. They stay searchable, but
# cannot open a human exchange. Reports and events have separate allowances.
LIMITED = {"notification", "peer", "interruption", "event", "operation", "ambiguous"}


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


def descriptor(row):
    """Read only the attribution prefix for long records, never parse partial JSON."""
    preview = row["preview"]
    # New rows start with fixed keys in sorted JSON order. The metadata
    # contains only identifiers and booleans. Quotes remain in the body.
    if preview.startswith(('{"actor":', '{"associations":', '{"before":')):
        actor = re.match(r'^\{"actor": "([a-z]+)"', preview)
        match = re.match(r'^\{(?:"actor": "[a-z]+", )?"associations": (\{[^{}]*\})?', preview)
        # A clipped ID list could conceal another call or result. Distinguish
        # an unknown set of IDs from a record with no associations.
        refs = {} if not match else (json.loads(match[1]) if match[1] else None)
        return (actor[1] if actor else row["role"], refs, '"before": [' in preview.partition('"blocks":')[0])
    if row["role"] in ("assistant", "user"):
        try:
            body = json.loads(preview)
        except ValueError:
            if '"kind": "tool_use"' in preview[:512]:
                return "operation", {}, False
            if re.search(r'"text": "\s*<(?:task-notification|command-|local-command-|agent-message)', preview[:512]):
                return "event", {}, False
        else:
            return provenance.presentation(row, body), {}, False
    return row["role"], {}, False


class Window:
    """A chronological projection. Adjacency is not proof of intent or completion."""

    def __init__(self, report=None, confirmed=None, *, binding=None, options=None):
        self.linked = bool(report and report.get("graph_linked") and report.get("graph_complete"))
        self.confirmed = confirmed or {}
        state = binding or {}
        self.aliases = {name for key in ("claude_command", "codex_alias", "codex_command")
                        for name in (state.get(key), getattr(options, key, None), getattr(options, "default_" + key, None))
                        if isinstance(name, str) and name}
        self.ambiguous = []
        self.possible_command = False
        self.previous_command = state.get("open_command")
        self.pending_peer = bool(report and report.get("pending_peer"))
        self.legacy_quotes = bool(binding and state.get("instructions_version", 1) < 5
                                  and not state.get("uncertain_instructions_version"))
        self.confirmed_reports = state.get("peer_evidence", {})
        self.held_reports = state.get("uncertain_peer_evidence", {})
        self.quote_anchors = state.get("quote_anchors", {})
        self.sent_reports = {}
        self.supplements = set()
        # A previous writer can append rows without ID metadata during
        # rollback. Archive-only recovery cannot reclassify those rows.
        self.complete_ids = self.linked and report.get("attribution") == provenance.ATTRIBUTION
        self.increment = False
        self.exchanges = []
        self.answers = []
        self.updates = []
        self.followups = []
        self.after_notice = False
        self.stopped = None
        self.review = []
        self.quote_only = set()
        self.summary = []
        self.events = []
        self.calls = {}
        self.results = {}
        self.latest_call = None
        self.latest_result = None
        self.open = False
        self.admin = False
        self.roles = {}
        self.dependencies = {}
        self.related_calls = {}

    def observe(self, seq, role, refs, review):
        self.roles[seq] = role
        if review or role == "peer":
            self.review.append(seq)
        if review and (role == "local" or (role == "assistant" and self.admin)):
            self.quote_only.add(seq)
        if role == "user":
            self.exchanges.append([seq])
            self.followups.append([])
            self.possible_command = False
            self.admin, self.open, self.after_notice = False, True, False
        elif role == "ambiguous":
            # Preserve both sides of possible prose without letting an
            # unverified alias take the place of a project request.
            self.ambiguous.append([seq])
            self.possible_command = True
            self.open = self.admin = False
        elif role == "assistant":
            if self.admin:
                return
            if self.possible_command:
                self.ambiguous[-1].append(seq)
            elif self.after_notice:
                self.updates.append(seq)
                if self.open:
                    self.followups[-1].append(seq)
            else:
                if self.open:
                    self.exchanges[-1].append(seq)
                self.answers.append(seq)
        elif role in ("notification", "interruption", "peer", "event", "local"):
            if role in ("interruption", "local"):
                self.open = False
                self.possible_command = False
            if role == "local":
                self.admin = True
            # Background traffic has its own timeline. It cannot consume
            # the reply slot of an answered request, or dismiss a command.
            # A notice before the first reply leaves that slot open.
            if role in ("notification", "peer", "event") and (
                    not self.open or len(self.exchanges[-1]) > 1):
                self.after_notice = True
            if role == "interruption" or refs.get("interrupted"):
                self.stopped = seq
            if role in ("notification", "interruption"):
                self.events.append((seq, refs))
        elif role == "summary":
            self.summary.append(seq)
        for key in refs.get("call", []):
            self.calls[key] = None if key in self.calls else seq
            self.latest_call = seq
        for key in refs.get("result", []):
            self.results[key] = None if key in self.results else seq
            self.latest_result = seq

    def resume(self, previous, delivered):
        # Only a successfully delivered, still verified, open user row can
        # connect a reply across an append. The text is not copied again.
        if type(previous) is int and str(previous) in delivered:
            self.observe(previous, "user", {}, False)

    def resume_command(self, db, seen):
        # A previously unknown alias can become explicit between transfers.
        n = self.previous_command
        if not self.open and type(n) is int and n in seen and str(n) in self.confirmed:
            row = db.execute("SELECT * FROM records WHERE seq=?", (n,)).fetchone()
            if row and row["lane"] != "other" and self.confirmed[str(n)] == row["digest"]:
                known = provenance.verified_command(history.visible_body(row["body"]), self.aliases)
                self.observe(n, "local" if known else "ambiguous", {}, False)

    def anchor(self, visible):
        if self.open and self.exchanges and len(self.exchanges[-1]) == 1 and self.exchanges[-1][0] in visible:
            return self.exchanges[-1][0]
        return None

    def anchors(self, db):
        if not self.complete_ids:
            self.calls.clear()
            self.results.clear()
        if not self.increment:
            for key, result in self.results.items():
                call = self.calls.get(key)
                if call and result and call < result:
                    self.related_calls.setdefault(result, []).append((call, key))
        for seq, refs in self.events[-1:]:
            for key in refs.get("notice", []):
                call = self.calls.get(key)
                result = self.results.get(key)
                if (not self.increment and call and call < seq
                        and (key not in self.results or (result and call < result))
                        and self.unique(db, key, 2 if result else 1)):
                    self.dependencies[seq] = [call]
        # Most recent substantive exchanges first. A local command or a
        # run of tool invocations cannot displace either side of a pair.
        for group in reversed(self.exchanges[-2:]):
            yield group[0]
            if len(group) > 1:
                yield group[-1]
        yield from self.answers[-1:]
        if self.stopped:
            yield self.stopped
        if self.events:
            last, _ = self.events[-1]
            yield last
            yield from self.dependencies.get(last, ())
        if not self.admin and self.latest_call and self.latest_call > max(self.answers[-1:] or [0]):
            yield self.latest_call
            if self.latest_result and self.latest_result > self.latest_call:
                yield self.latest_result
        yield from self.review[-1:]
        # A preamble may have preceded the first notice. Keep the text
        # immediately following it without attributing it to the request.
        for replies in reversed(self.followups[-2:]):
            yield from replies[:1]
        yield from self.updates[-1:]
        if self.ambiguous:
            exchange = self.ambiguous[-1]
            yield from exchange[:2]
            yield exchange[-1]
        # Reserve the actual exchange, even when arbitrarily many monitor
        # replies follow it. Remaining room, not a message count, bounds it.
        for group in reversed(self.exchanges[-2:]):
            yield from reversed(group[1:-1])
        for group in reversed(self.exchanges[-5:-2]):
            yield group[0]
        for group in reversed(self.exchanges[-5:-2]):
            if len(group) > 1:
                yield group[-1]
        for group in self.exchanges[:2]:
            yield group[0]
        yield from self.summary[-1:]

    @staticmethod
    def unique(db, key, expected):
        count = db.execute("SELECT n FROM tool_counts WHERE id=?", (key,)).fetchone()
        return bool(count and count[0] == expected)

    def supporting_pairs(self, db, chosen, after):
        """One short, directly linked operation and result at the start of a recent request.

        Require unique IDs across the archive, including the unseen prefix
        on an incremental transfer. Adjacency alone is insufficient.
        """
        @lru_cache(maxsize=8)
        def candidate(n):
            return db.execute(
                "SELECT * FROM records WHERE seq=? AND length(CAST(body AS BLOB)) <= 3072 "
                "AND EXISTS (SELECT 1 FROM links WHERE id=records.message_id AND first_offset=last_offset)",
                (n,)).fetchone()

        def role_at(n):
            if n > after:
                return self.roles.get(n)
            row = candidate(n)
            if row and self.confirmed.get(str(n)) == row["digest"]:
                return provenance.presentation(row, json.loads(row["body"]))

        prompts = [group[0] for group in reversed(self.exchanges[-2:])]
        if after and len(prompts) < 2 and role_at(after + 1) in ("operation", "tool"):
            # The cut may fall inside prompt -> optional preamble -> call
            # -> result. Prove the prefix from the exact confirmed rows.
            for n in range(after, max(after - 3, 0), -1):
                if role_at(n) == "user":
                    if n not in prompts:
                        prompts.append(n)
                    break
        for prompt in prompts:
            if prompt not in chosen and str(prompt) not in self.confirmed:
                continue
            # Allow a short assistant preamble, never step past another
            # request, interruption, administrative event or compaction.
            call = prompt + 1
            if role_at(call) == "assistant":
                call += 1
            result = call + 1
            if result <= after or role_at(call) != "operation" or role_at(result) != "tool":
                continue
            chain = [candidate(n) for n in range(prompt, result + 1)]
            if any(row is None or row["lane"] not in ("active", "before_compaction") for row in chain):
                continue
            if any(a["message_id"] != b["parent_id"] or a["lane"] != b["lane"]
                   for a, b in zip(chain, chain[1:])):
                continue
            if any(len({row[key] for row in chain if row[key]}) > 1 for key in ("cwd", "branch")):
                continue
            bodies = [json.loads(row["body"]) for row in chain]
            if any(b.get("before") or len(b["blocks"]) != 1 for b in bodies):
                continue
            operation, output = (b["blocks"][0] for b in bodies[-2:])
            key = operation.get("id")
            if (not key or (call > after and self.calls.get(key) != call) or self.results.get(key) != result
                    or output.get("tool_use_id") != key or not output["text"].strip()
                    or any(marker in b["text"] for b in (operation, output)
                           for marker in ("[resultado omitido", "[detalhes de operação sensível",
                                          "[bloco privado omitido]", "[credencial omitida]", "[valor omitido]"))):
                continue
            if self.unique(db, key, 2):
                yield chain[-2:]

    def missing_reports(self, db, seen):
        """Upgrade a verified host without replaying it or an uncertain quote."""
        for n in reversed(self.review):
            seq = str(n)
            origin = self.confirmed.get(seq) or self.quote_anchors.get(seq)
            if n not in seen or not origin or self.roles[n] == "peer":
                continue
            if seq in self.quote_anchors and seq not in self.confirmed_reports:
                continue
            if not self.legacy_quotes and seq not in self.confirmed_reports:
                # Experimental v5 deliveries with no separate receipt may
                # already include the quote. Never infer absence in that case.
                continue
            row = db.execute("SELECT * FROM records WHERE seq=?", (n,)).fetchone()
            if not row or origin != row["digest"]:
                continue
            known = set(self.confirmed_reports.get(seq, ())).union(self.held_reports.get(seq, ()))
            for stamp, quote in history.peer_evidence(row):
                if stamp not in known:
                    yield n, stamp, quote

    def guide(self, chosen, seen, *, repair=False):
        """Only fixed labels and pointers. Never promote quotes to instructions."""
        visible = set(chosen) | set(seen)
        hints = []
        for group in reversed(self.exchanges[-3:]):
            prompt = group[0]
            if prompt not in visible and group[-1] not in visible:
                continue
            if len(group) > 1:
                last = group[-1]
                end = str(last) if last in visible else f"{last} (see history)"
            else:
                end = "no reply identified"
            hints.append(f"{prompt} -> {end}")
        if hints:
            hints = ["User -> subsequent Claude text: " + ", ".join(hints)]
        if self.ambiguous and self.ambiguous[-1][0] in visible:
            group = self.ambiguous[-1]
            link = f" -> {group[-1]}" if len(group) > 1 and group[-1] in visible else ""
            hints.append(f"Possible command, alias unverified: {group[0]}{link}")
        if self.answers and self.answers[-1] in visible:
            hints.append(f"Last Claude text: {self.answers[-1]}")
        if self.updates and self.updates[-1] in visible:
            hints.append(f"After host event: {self.updates[-1]}")
        if self.stopped in visible and self.events[-1][0] != self.stopped:
            hints.append(f"Interrupted event: {self.stopped}")
        if self.events:
            last, info = self.events[-1]
            if last in visible:
                activity = self.dependencies.get(last)
                label = "Interrupted event" if info.get("interrupted") or self.roles[last] == "interruption" else "Host event"
                hints.append(f"{label}: {last}" + (f" for operation {activity[0]}" if activity else ""))
        if self.review:
            last = self.review[-1]
            if last in chosen or self.confirmed_reports.get(str(last)) or (
                    last in visible and self.roles[last] == "peer"):
                hints.append(f"Peer evidence: {last}")
            elif last in visible:
                hints.append(f"Peer report in local history: {last}")
        if self.pending_peer:
            hints.append("Pending peer report without a verified host")
        if repair:
            changes = [str(n) for n in sorted(seen)
                       if self.roles.get(n) in ("notification", "local", "peer", "event", "interruption")]
            if changes:
                hints.append("Earlier non-request rows: " + ",".join(changes[-8:]))
        return ". ".join(hints)


def plan(db, after, seen, fingerprints, bands, window=None):
    rank_preview = lru_cache(maxsize=64)(ranking)
    eligible = []
    headings = []
    window = window or Window()
    window.increment = bool(after)
    if after:
        window.resume_command(db, seen)
    for row in descriptors(db, after):
        seq, fingerprint = row["seq"], row["digest"]
        role, refs, review = descriptor(row)
        if window.quote_anchors.get(str(seq)) == fingerprint:
            # A refresh may no longer have the one-off alias. Its verified
            # administrative exchange still cannot become a human request.
            role = "local"
        elif (role in ("user", "ambiguous") and window.aliases
                and (review or "plugin" in row["preview"].lower())):
            # A long preceding quote can push the entire command outside
            # the preview. Examine only the host's own text for a match.
            raw = row["preview"]
            if len(raw) == 3072:
                raw = db.execute("SELECT * FROM records WHERE seq=?", (seq,)).fetchone()["body"]
            if provenance.verified_command(history.visible_body(raw), window.aliases):
                role = "local"
        if refs is None:
            window.complete_ids = False
            refs = {}
        if fingerprint in fingerprints and seq not in seen:
            if refs:
                window.complete_ids = False
            continue
        window.observe(seq, role, refs, review)
        if seq in seen or role not in BASE or window.admin:
            continue
        score = rank_preview(role, row["preview"])
        eligible.append((seq, role, score))
        if role == "user" and score < 7 and short_heading(row["preview"]):
            headings.append(seq)
    mandatory = list(dict.fromkeys(n for n in window.anchors(db) if n not in seen))
    omitted = set(mandatory)
    ranked = [{role: [] for role in ROLE_ORDER} for _ in range(bands)]
    total = max(1, len(eligible))
    for index, (seq, role, score) in enumerate(eligible):
        if role == "summary" and seq not in window.summary[-2:]:
            continue
        if seq not in omitted and score >= (6 if role == "tool" else 7):
            band = index * bands // total
            ranked[band][role].append((score, seq))
    for band in ranked:
        for bucket in band.values():
            bucket.sort(reverse=True)
    return mandatory, ranked, len(eligible), [n for n in headings if n not in omitted]


def ordered(ranked):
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


def choose(db, budget, seen, *, after=0, fingerprints=(), render, body_text, metrics=None, window=None, repair=False):
    if budget <= 0:
        return "", [], 0
    delivered = set(fingerprints)
    window = window or Window()
    mandatory, ranked, available, headings = plan(db, after, seen, delivered, 12 if budget >= 50_000 else 6, window)
    priority = set(mandatory)
    reviews = set(window.review)
    recent = {n for group in window.exchanges[-2:] for n in group}
    shortened = []
    if repair:
        # Only the historical portion is restricted to gap repair. Keep
        # the ordinary ranked selection for new evidence after the watermark.
        for band in ranked:
            for role, bucket in band.items():
                band[role] = [(score, n) for score, n in bucket if n > repair]
        headings = [n for n in headings if n > repair]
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
    limits.update(dict.fromkeys(LIMITED, min(width, 700)))
    # Reserve both ends of a recent exchange before ranking isolated rows.
    # Within a tight budget replies often need more space than questions.
    if mandatory:
        limits["assistant"] = min(5000, max(width, budget // 4))

    def evidence(row):
        if row["seq"] in window.quote_only:
            body = history.visible_body(row["body"])
            return history.peer_text(body) if body.get("before") else ""
        return body_text(row)

    def reserve_pair(pair):
        # Never fit a short supporting pair by clipping one of its halves.
        # A previous delivery can stand in only for an exact, confirmed row.
        nonlocal amount
        parts = []
        for row in pair:
            n, digest = row["seq"], row["digest"]
            if n in chosen or window.confirmed.get(str(n)) == digest:
                continue
            if n in seen or digest in delivered:
                return
            role = window.roles[n]
            text = evidence(row)
            value = render(row, size=len(text), value=text)
            other = pair[1] if n == pair[0]["seq"] else pair[0]
            if window.confirmed.get(str(other["seq"])) == other["digest"]:
                value += f'\n[Related row {other["seq"]} previously delivered]'
            cost = len(value.encode()) + 16
            parts.append((n, role, digest, value, cost))
        if amount + sum(part[-1] for part in parts) > budget:
            return
        for n, role, digest, value, cost in parts:
            chosen[n] = value
            delivered.add(digest)
            role_used[role] += cost
            amount += cost

    def with_dependencies(numbers):
        for number in numbers:
            yield number
            if number in chosen:
                yield from window.dependencies.get(number, ())
                for call, key in window.related_calls.get(number, ()):
                    if window.unique(db, key, 2):
                        yield call

    def supplement():
        nonlocal amount
        for n, stamp, quote in window.missing_reports(db, seen):
            prefix = "\n\n" if n in chosen else f"[{n} · additional peer evidence]\n"
            cost = len((prefix + quote).encode()) + 16
            if amount + cost <= budget:
                chosen[n] = chosen.get(n, "") + prefix + quote
                window.supplements.add(n)
                window.sent_reports.setdefault(str(n), []).append(stamp)
                amount += cost
            else:
                # A later explicit refresh can supply the omitted report.
                window.sent_reports.setdefault(str(n), [])

    def complete_exchange():
        nonlocal amount
        # Per-excerpt limits are reservations, not fixed cuts through
        # a reply. Spend spare bytes on the exchange before ranked rows.
        for n in shortened:
            row = db.execute("SELECT * FROM records WHERE seq=?", (n,)).fetchone()
            text = evidence(row)
            whole = render(row, size=len(text), value=text)
            extra = len(whole.encode()) - len(chosen[n].encode())
            if amount + extra <= budget:
                amount += extra
                chosen[n] = whole
                counts["context_truncated"] -= 1

    def candidates():
        yield from with_dependencies(mandatory)
        supplement()
        # The private count index covers the entire verified history.
        if window.complete_ids:
            for pair in window.supporting_pairs(db, chosen, after):
                reserve_pair(pair)
        complete_exchange()
        for exchange in reversed(window.ambiguous):
            yield from exchange
        yield from reversed(window.review)
        yield from with_dependencies(chain(ordered(ranked), reversed(headings)))
        # Lower priority than the primary exchange and ranked evidence.
        # Do not impose a count cutoff on a possible late answer.
        for replies in reversed(window.followups[-2:]):
            yield from replies

    for seq in candidates():
        if seq in chosen or seq in seen:
            continue
        if budget - amount < 200:
            break
        row = db.execute("SELECT * FROM records WHERE seq=?", (seq,)).fetchone()
        if row is None:
            continue
        role = window.roles[seq]
        allowed = min(budget - amount, role_budget.get(role, budget) - role_used[role])
        if allowed < 200:
            continue
        step = time.perf_counter_ns()
        digest = row["digest"]
        if digest in delivered:
            dedup_time += time.perf_counter_ns() - step
            continue
        body = evidence(row)
        if not body and seq in window.quote_only:
            continue
        # Identical human statements and short results can be independent events.
        # Compress only long, repeated output in the selected view.
        signature = ((role, hashlib.blake2b(body.encode("utf-8"), digest_size=16).digest())
                     if role in {"tool", "assistant"} and len(body) > 2048 else (role, seq))
        if signature in body_signatures and seq not in priority:
            counts["context_duplicate_text"] += 1
            dedup_time += time.perf_counter_ns() - step
            continue
        dedup_time += time.perf_counter_ns() - step
        limit = limits["peer" if seq in window.quote_only else role]
        if seq in reviews and seq in priority:
            limit = max(limit, min(3200, budget // 4))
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
        if len(body) > limit and (seq in recent or seq in reviews):
            shortened.append(seq)
    for n in reviews.intersection(chosen).difference(window.supplements):
        row = db.execute("SELECT * FROM records WHERE seq=?", (n,)).fetchone()
        quotes = list(history.peer_evidence(row))
        if quotes:
            # A clipped tail is not proof of delivery of the full quotation.
            complete = chosen[n].endswith("\n\n".join(quote for _, quote in quotes))
            window.sent_reports[str(n)] = [stamp for stamp, _ in quotes] if complete else []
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
