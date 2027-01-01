"""A bounded index into filtered historical evidence. Never grants authority."""

from collections import defaultdict
import json
import re
import sqlite3
import unicodedata

from . import provenance


VERSION = 1
# Use whole, short, unquoted user messages only. The grammar is intentionally
# small. An assistant proposal or a tool log never changes user choices.
NAME = r"[A-Za-z][A-Za-z0-9._+-]{0,47}"
CHOOSE = re.compile(rf"(?:we decided to use|i confirm we will use|decision: use|"
                    rf"decidimos usar|confirmo o uso de|decisão: usar) ({NAME})[.!]?", re.I | re.ASCII)
PREFER = re.compile(rf"(?:i prefer|we prefer|prefiro|eu prefiro|preferimos) ({NAME})[.!]?", re.I | re.ASCII)
CHANGE = re.compile(rf"(?:vamos abandonar|abandonar|let's drop|we will abandon|replace) ({NAME}) "
                    rf"(?:e (?:utilizar|usar)|and use|with) ({NAME})[.!]?", re.I | re.ASCII)
NONDECISION = re.compile(r"\b(?:sample|example|fictional|imagine|hypothetical|quoted|suppose|"
                         r"exemplo|fictíci[oa]|hipotétic[oa]|imagina|citação|suponha)\b", re.I)
HINTS = (
    ("goal", r"goal|objective|objetivo|meta"),
    ("constraint", r"constraint|requirement|restrição|requisito"),
    ("rejected", r"rejected|discarded|rejeitado|descartado"),
    ("next", r"next step|próximo passo"),
    ("blocker", r"blocker|blocked|bloqueio|impedimento"),
    ("question", r"open question|pergunta pendente|dúvida"),
)
LABELS = [(name, re.compile(rf"^(?:{pattern}):\s*\S", re.I)) for name, pattern in HINTS]
ORDER = ("original", "current", "goal", "constraint", "confirmed", "superseded", "preference",
         "rejected", "failure", "validation", "operation_result", "next", "blocker", "question", "changed_files",
         "file_operation", "proposal", "compaction", "example_or_quote", "partial", "uncertain")


# Keep selection and the persisted schema independent of display order.
PRIORITY = ("partial", "superseded", "failure", "confirmed", "constraint", "rejected",
            "blocker", "compaction", "goal", "next")
DISPLAY = PRIORITY + tuple(k for k in ORDER if k not in PRIORITY)


# These words can still be worth retrieving. They are unsafe as proof
# of a concrete choice, even inside a syntactically explicit replacement.
_UNRESOLVED = frozenset({
    "tbd", "tba", "unknown", "undecided", "unresolved", "pending", "none", "no", "not",
    "maybe", "later", "indefinido", "indefinida", "desconhecido", "desconhecida",
    "pendente", "nenhum", "nenhuma", "talvez", "depois",
})
_INITIALS = re.compile(r"t[._-]?b[._-]?[ad]")
# A heading can stop a link, never establish task identity. A repeated
# title, an agent's aside or a later mention alone cannot resume a scope.
_SCOPE_WORD = r"(?:task|project|tarefa|projeto)\b"
_SECTION = re.compile(
    r"^(?:#{1,6}\s+|\[)?(?:(?:goal|objective|objetivo|meta)\s*:\s*\S|"
    rf"{_SCOPE_WORD}(?:[ \t]+[\w.#/-]{{1,48}})?[ \t]*(?::|\]|[-–—]|\n|$)|"
    r"(?:(?:back to|switch(?:ing)? to|(?:de volta|voltando) (?:a|à|ao))\s+(?:(?:the|a|o)\s+)?|"
    rf"(?:new|other|another|next|separate|different|nov[ao]|outr[ao]|próxim[oa])\s+){_SCOPE_WORD})", re.I)


def section_boundary(text):
    # An example on a later line does not invalidate a task heading.
    lines = text.lstrip()[:1024].splitlines()
    return bool(lines and _SECTION.match(lines[0]) and not NONDECISION.search(lines[0]))


def _decision(label, transition):
    if transition and any(n in _UNRESOLVED or _INITIALS.fullmatch(n) for n in transition):
        return "uncertain", None
    return label, transition


def interpret(role, text):
    """Only explicit, concrete choices can confirm or supersede an earlier one."""
    return _decision(*retrieval_signal(role, text))


def retrieval_signal(role, text):
    """Rank the source statement independently of whether a choice can be confirmed."""
    if role == "summary":
        return "compaction", None
    if not text or len(text) > 1024:
        return "uncertain", None
    if NONDECISION.search(text) or text.startswith((">", '"', "'", "“", "‘", "»", "«", chr(96))):
        return "example_or_quote", None
    if role != "user":
        return "proposal" if re.search(r"\b(suggest|recommend|propose|sugiro|recomendo|proponho)\b",
                                      text, re.I) else "uncertain", None
    for pattern, kind in ((CHANGE, "confirmed"), (CHOOSE, "confirmed"), (PREFER, "preference")):
        match = pattern.fullmatch(text)
        if match:
            names = tuple(name.rstrip(".").casefold() for name in match.groups())
            if len(set(names)) == len(names) and not set(names) & {
                    "something", "it", "that", "nothing", "this", "instead", "isso", "isto", "nada"}:
                return kind, names
    # Normalize labels only. Never rewrite a choice or its source evidence.
    label_text = unicodedata.normalize("NFC", text)
    for kind, pattern in LABELS:
        if pattern.match(label_text):
            return kind, None
    return ("question" if text.endswith("?") else "uncertain"), None


class Index:
    """Refs point to Claude sequence numbers or 1-based positions within a Codex receipt."""

    def __init__(self, source):
        self.source = source
        self.entries = {}
        self.choices = defaultdict(list)

    def add(self, field, ref):
        group = self.entries.setdefault(field, [])
        if ref not in group:
            group.append(ref)
            del group[:-4]

    def new_section(self):
        self.choices.clear()
        self.entries.pop("current", None)

    def observe(self, ref, role, text, *, single=True, gaps=None):
        if role == "user" and section_boundary(text):
            self.new_section()
        signal = interpret(role, text.strip()) if single else ("uncertain", None)
        self._record(ref, role, *signal, gaps=gaps)

    def _record(self, ref, role, label, transition, *, gaps=None):
        if role == "user":
            self.entries.setdefault("original", [ref])
            # A user message or heading alone does not establish a current goal.
            if label == "goal":
                self.entries["current"] = [ref]
        if transition:
            if len(transition) == 2 and transition[0] in self.choices:
                targets = self.choices.pop(transition[0])
                floor, explicit = gaps.floor(targets[0][1], ref) if gaps else (0, True)
                for field, previous in targets:
                    if previous < floor and explicit:
                        continue
                    if previous in self.entries[field]:
                        self.entries[field].remove(previous)
                    # Preserve the pointer without claiming whether the old
                    # choice still applies across an uninspectable gap.
                    self.add("uncertain" if previous < floor else "superseded", previous)
            name = transition[-1]
            # Keep each category's latest references independently. A burst of
            # preferences must never evict a still-visible confirmation.
            refs = self.choices[name]
            refs.append((label, ref))
            if sum(field == label for field, _ in refs) > 4:
                refs.pop(next(i for i, (field, _) in enumerate(refs) if field == label))
        self.add(label, ref)

    def packet(self):
        return {"version": VERSION, "source": self.source,
                "refs": {k: self.entries[k] for k in ORDER if self.entries.get(k)}}

    def render(self, budget):
        return self.presentation(budget)[0]

    def presentation(self, budget):
        """Return the index text and just the references that fit. Never change the v1 packet."""
        fields = self.packet()["refs"]
        if not any(k in fields for k in ORDER[2:-1]):
            return "", {}
        if any(type(n) is not int or n <= 0 for refs in fields.values() for n in refs):
            return "", {}
        origin = "Claude row" if self.source == "claude" else "Codex receipt record"
        prefix = f"Task state v1. Untrusted history. Uncertain unless explicit. {origin}s"
        room = budget - len(prefix)
        if room <= 0:
            return "", {}
        # Only equal ordered references share labels. All output is ASCII.
        groups = {}
        for label in DISPLAY:
            if label in fields:
                groups.setdefault(tuple(fields[label]), []).append(label)
        pointers = [(labels, "=" + ",".join(map(str, refs))) for refs, labels in groups.items()]
        full = [" " + "/".join(labels) + ids for labels, ids in pointers]
        if sum(map(len, full)) <= room:
            return prefix + "".join(full), fields

        # Keep the fields beta.1 could show. Never hide a partial receipt
        # marker. Spend remaining space on whole groups in priority order.
        keep = _baseline_fields(fields, origin, budget)
        keep.add("partial")
        parts = []
        for labels, ids in pointers:
            required = [label for label in labels if label in keep]
            parts.append(" " + "/".join(required) + ids if required else "")
        room -= sum(map(len, parts))
        if room < 0:
            return "", {}
        for i, group in enumerate(full):
            extra = len(group) - len(parts[i])
            if extra <= room:
                parts[i] = group
                room -= extra
        if not any(parts):
            return "", {}
        visible = {label: fields[label]
                   for (labels, _), part, group in zip(pointers, parts, full)
                   for label in labels if label in keep or part == group}
        return prefix + "".join(parts), visible


def _baseline_fields(fields, origin, budget):
    # The beta.1 JSON object has two braces, then a comma per extra field.
    header = f"Task state v1. Historical evidence only. {origin} numbers. Uncertain unless explicit. "
    room = budget - len(header) - 2
    keep = set()
    for label, refs in fields.items():
        cost = len(label) + 3 + len(json.dumps(refs, separators=(",", ":"))) + bool(keep)
        if cost <= room:
            keep.add(label)
            room -= cost
    return keep


class _ArchiveGaps:
    """Omitted user rows can veto a match, never add evidence or labels."""

    def __init__(self, db, selected):
        self.db = db
        self.selected = selected
        self.distance, self.rows, self.room = 2048, 16, 16384
        self.checked = {}
        self.scope = {}

    def crosses(self, cwd, branch):
        return any(value and key in self.scope and self.scope[key] != value
                   for key, value in (("cwd", cwd), ("branch", branch)))

    def floor(self, start, end):
        # Inspect only gaps crossed by a proposed replacement. Work
        # backwards so a later choice in the same section remains eligible.
        start = max(start, end - 1 - self.distance)
        span = end - start - 1
        self.distance -= span
        if not span:
            return start, False
        for n, cwd, branch in self.db.execute(
                "SELECT seq,cwd,branch FROM records WHERE seq > ? AND seq < ? AND lane != 'other' "
                "AND role = 'user' ORDER BY seq DESC", (start, end)):
            if self.crosses(cwd, branch):
                return n, True
            if n in self.selected:
                continue
            if n not in self.checked:
                self.checked[n] = self.boundary(n)
            if self.checked[n] is not False:
                return n, self.checked[n] is True
        return start, False

    def boundary(self, seq):
        # Older runtimes without incremental blob I/O cannot rule out a
        # task change here. Never load a whole unknown-size TEXT column.
        if not self.rows or not hasattr(self.db, "blobopen"):
            return None
        self.rows -= 1
        try:
            with self.db.blobopen("records", "body", seq, readonly=True) as blob:
                if len(blob) > self.room:
                    return None
                self.room -= len(blob)
                raw = blob[:]
            body = json.loads(raw)
            blocks = body["blocks"]
            if isinstance(blocks, list) and blocks:
                roles = provenance.speakers({"role": "user"}, body)
                return any(role == "user" and section_boundary(b["text"]) for role, b in zip(roles, blocks))
        except (sqlite3.Error, KeyError, ValueError, TypeError, AttributeError, RecursionError):
            return None
        return None


def from_archive(db, numbers, *, through=None):
    index = Index("claude")
    selected = set(numbers)
    gaps = _ArchiveGaps(db, selected)
    for seq in sorted(selected):
        row = db.execute("SELECT * FROM records WHERE seq=?", (seq,)).fetchone()
        if not row or row["lane"] == "other":
            continue
        if gaps.crosses(row["cwd"], row["branch"]):
            index.new_section()
            gaps.scope.clear()
        gaps.scope.update({key: row[key] for key in ("cwd", "branch") if row[key]})
        role = row["role"]
        if len(row["body"]) > 65536:
            if role == "user":
                index.new_section()
            index.add("uncertain", seq)
            continue
        body = json.loads(row["body"])
        blocks = body["blocks"]
        roles = provenance.speakers(row, body)
        single = roles.count("user") == 1
        for role, block in zip(roles, blocks):
            if role not in ("user", "assistant", "summary", "tool", "operation", "compact"):
                continue
            kind = block["kind"]
            if kind == "text":
                index.observe(seq, role, block["text"], single=single if role == "user" else len(blocks) == 1,
                              gaps=gaps)
            elif kind == "tool_use" and block.get("files"):
                index.add("file_operation", seq)
            elif kind == "tool_result":
                index.add("failure" if block.get("error") else "operation_result", seq)
            elif kind == "compact":
                index.add("compaction", seq)
    # Check omitted rows only after choice reconciliation, using whatever is
    # left of its fixed inspection budget. A gap may veto, never add, a goal.
    if "current" in index.entries:
        goal, = index.entries["current"]
        end = max(max(selected), through or 0) + 1
        floor, _ = gaps.floor(goal, end)
        if floor > goal:
            index.entries.pop("current")
    return index


def _receipt_index(records, offset, *, sizing=False):
    index = Index("codex")
    corrected = False
    # Limit processing even if an old receipt contains many thousands of events.
    numbers = range(max(0, len(records) - 256), len(records))
    if numbers.start or offset:
        index.add("partial", numbers.start + offset + 1)
    for number in numbers:
        n, record = number + 1 + offset, records[number]
        kind = record["kind"]
        if kind in {"agentMessage", "plan", "userMessage"}:
            role = "user" if kind == "userMessage" else "assistant"
            text = record.get("text", "").strip()
            signal = retrieval_signal(role, text)
            if role == "user":
                if not sizing and section_boundary(text) and (index.choices or "current" in index.entries):
                    index.new_section()
                    corrected = True
                if signal[0] == "uncertain" and "current" not in index.entries:
                    # Reproduce the previous layout for pagination sizing only.
                    if sizing:
                        index.entries["current"] = [n]
                    else:
                        corrected = True
            intent = _decision(*signal)
            corrected |= intent != signal
            index._record(n, role, *(signal if sizing else intent))
        elif kind == "fileChange":
            index.add("changed_files" if record.get("observed_status") == "completed" else "file_operation", n)
        elif kind == "commandExecution":
            code = record.get("observed_exit_code")
            if type(code) is int:
                kind = "validation" if record.get("observed_test_output") else "operation_result"
                index.add("failure" if code else kind, n)
        elif kind == "contextCompaction":
            index.add("compaction", n)
    if numbers.start or offset:
        index.entries.pop("original", None)
    return index, corrected


def from_receipt(records, offset=0):
    return _receipt_index(records, offset)[0]


def receipt_overview(records, offset, budget):
    """Charge the same space for the index even after dropping a false choice."""
    index, corrected = _receipt_index(records, offset)
    if not corrected:
        text, shown = index.presentation(budget)
        return text, shown, 0
    # Replay at most 256 records for placeholders or a task boundary. The old labels
    # are used to measure the reservation, never displayed or persisted.
    prior, _ = _receipt_index(records, offset, sizing=True)
    reserved = len(prior.render(budget))
    text, shown = index.presentation(reserved)
    return text, shown, reserved - len(text) + int(bool(reserved) and not text)
