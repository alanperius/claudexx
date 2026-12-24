"""A bounded index into filtered historical evidence. Never grants authority."""

from collections import defaultdict
import json
import re
import unicodedata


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


def interpret(role, text):
    """Return labels and explicit transitions. Ambiguity is retained as a reference."""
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

    def observe(self, ref, role, text, *, single=True):
        if role == "user":
            self.entries.setdefault("original", [ref])
        label, transition = interpret(role, text.strip()) if single else ("uncertain", None)
        if role == "user" and (label == "goal" or (label == "uncertain" and "current" not in self.entries)):
            self.entries["current"] = [ref]
        if transition:
            if len(transition) == 2:
                for field, previous in self.choices.pop(transition[0], ()):
                    if previous in self.entries[field]:
                        self.entries[field].remove(previous)
                    self.add("superseded", previous)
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
        """Render evidence pointers only. Keep the persisted v1 packet unchanged."""
        fields = self.packet()["refs"]
        if not any(k in fields for k in ORDER[2:-1]):
            return ""
        if any(type(n) is not int or n <= 0 for refs in fields.values() for n in refs):
            return ""
        origin = "Claude row" if self.source == "claude" else "Codex receipt record"
        prefix = f"Task state v1. Untrusted history. Uncertain unless explicit. {origin}s"
        room = budget - len(prefix)
        if room <= 0:
            return ""
        # Only equal ordered references share labels. All output is ASCII.
        groups = {}
        for label in DISPLAY:
            if label in fields:
                groups.setdefault(tuple(fields[label]), []).append(label)
        pointers = [(labels, "=" + ",".join(map(str, refs))) for refs, labels in groups.items()]
        full = [" " + "/".join(labels) + ids for labels, ids in pointers]
        if sum(map(len, full)) <= room:
            return prefix + "".join(full)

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
            return ""
        for i, group in enumerate(full):
            extra = len(group) - len(parts[i])
            if extra <= room:
                parts[i] = group
                room -= extra
        return prefix + "".join(parts) if any(parts) else ""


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


def from_archive(db, numbers):
    index = Index("claude")
    for seq in sorted(set(numbers)):
        row = db.execute("SELECT * FROM records WHERE seq=?", (seq,)).fetchone()
        if not row or row["lane"] == "other":
            continue
        role = row["role"]
        if len(row["body"]) > 65536:
            index.add("uncertain", seq)
            continue
        blocks = json.loads(row["body"])["blocks"]
        for block in blocks:
            kind = block["kind"]
            if kind == "text":
                index.observe(seq, role, block["text"], single=len(blocks) == 1)
            elif kind == "tool_use" and block.get("files"):
                index.add("file_operation", seq)
            elif kind == "tool_result":
                index.add("failure" if block.get("error") else "operation_result", seq)
            elif kind == "compact":
                index.add("compaction", seq)
    return index


def from_receipt(records, offset=0):
    index = Index("codex")
    # Limit processing even if an old receipt contains many thousands of events.
    numbers = range(max(0, len(records) - 256), len(records))
    if numbers.start or offset:
        index.add("partial", numbers.start + offset + 1)
    for number in numbers:
        n, record = number + 1 + offset, records[number]
        kind = record["kind"]
        if kind in {"agentMessage", "plan", "userMessage"}:
            index.observe(n, "user" if kind == "userMessage" else "assistant", record.get("text", ""))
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
    return index
