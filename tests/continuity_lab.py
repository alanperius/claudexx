"""Offline, single-operator benchmark journal. No client, transport or credential access.

Each folder represents one frozen study. Only sanitized synthetic answers belong
here. There is deliberately no path from a rehearsal to authenticated evidence.
"""
import hashlib
import json
import os
from pathlib import Path
import tempfile


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                                     separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def require(condition):
    if not condition:
        raise ValueError("protocol mismatch")


def publish(path, data):
    """No replacement or partial final JSON. An interruption can leave a private staging file."""
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(json.dumps(data, ensure_ascii=True, allow_nan=False).encode())
            stream.flush()
            os.fsync(stream.fileno())
            os.link(temp, path)
        finally:
            temp.unlink()
    if os.name == "posix":
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def verdict(clean, complete, issues):
    if clean is not True or complete is not True:
        return "inconclusive"
    return "invalid" if issues else "simulated-ok"


def inventory(items):
    """Canonicalize key and registration order only. Keep source and identity exact."""
    require(type(items) is list and 0 < len(items) <= 128)
    names = set()
    for item in items:
        require(type(item) is dict and set(item) == {"name", "path", "source"})
        name = item["name"]
        require(type(name) is str and name and name.casefold() not in names)
        require(item["path"] == "builtin" and item["source"] == name + "@builtin")
        names.add(name.casefold())
    return sorted(map(digest, items))


class Study:
    def __init__(self, directory, questions, reference, model, effort):
        self.root = Path(directory)
        require(self.root.resolve(strict=True) == self.root and self.root.is_dir())
        if os.name == "posix":
            require(self.root.stat().st_uid == os.getuid() and not self.root.stat().st_mode & 0o077)
        self.questions = tuple(digest(q) for q in questions)
        require(0 < len(self.questions) <= 6 and all(0 < len(q.encode()) <= 8000 for q in questions))
        self.reference = sorted(reference)
        self.model, self.effort = model, effort
        plan = dict(questions=self.questions, reference=self.reference, model=model, effort=effort,
                    source="simulation", authenticated_budget=0)
        self.pin = digest(plan)
        path = self.root / "plan"
        if not path.exists():
            require(not list(self.root.iterdir()))
            publish(path, plan)
        require(self.read("plan") == json.loads(json.dumps(plan)))

    def read(self, key):
        p = self.root / key
        require(not p.is_symlink())
        return json.loads(p.read_bytes()) if p.is_file() else None

    def start(self, i, question, session, preflight):
        require(type(i) is int and 0 <= i < len(self.questions))
        require(digest(self.read("plan")) == self.pin and digest(question) == self.questions[i])
        require(type(session) is str and session)
        require(preflight.get("fixture") is True and preflight == dict(model=self.model, effort=self.effort, fixture=True,
                                  hooks="disabled", provider="loopback", tools=[], mcp=[]))
        for before in range(i):
            require(self.status(before) == "simulated-ok")
            require(self.read(str(before) + ".sent")["session"] != digest(session))
        require(all(self.status(j) == "unused" for j in range(i, len(self.questions))))
        tag = str(i)
        publish(self.root / (tag + ".sent"), dict(session=digest(session), pin=self.pin, slot=i))
        return Collector(self, tag)

    def status(self, i):
        require(type(i) is int and 0 <= i < len(self.questions))
        require(digest(self.read("plan")) == self.pin)
        tag = str(i)
        sent = self.read(tag + ".sent")
        files = {f.name for f in self.root.glob(tag + ".*")}
        if sent is None:
            require(not files)
            return "unused"
        require(sent["slot"] == i and sent["pin"] == self.pin)
        record = self.read(tag + ".answer")
        decision = self.read(tag + ".decision")
        if decision is not None:
            require(decision["record"] == digest(record) and decision["attempt"] == digest(sent))
            if record is not None:
                require(record["attempt"] == digest(sent) and record["source"] == "simulation")
            for name, expected in decision["captures"].items():
                require(name.startswith(tag + ".") and Path(name).name == name)
                require(digest(self.read(name)) == expected)
            require(files == set(decision["captures"]) | {tag + ".sent", tag + ".decision"})
            require(decision["status"] == verdict(decision["clean"], decision["complete"], decision["issues"]))
            if decision["status"] == "simulated-ok":
                require(record and not decision["issues"] and tag + ".part0" in files)
            return decision["status"]
        return "inconclusive"  # Reserved attempts never become eligible again.


class Collector:
    """Feed allowlisted event projections. Commit the answer before grading the stream."""
    def __init__(self, study, tag):
        self.study, self.tag = study, tag
        self.sent = study.read(tag + ".sent")
        self.issues = set()
        self.captures = {}
        self.init = self.final = self.parts = 0

    def path(self, ext):
        return self.study.root / (self.tag + "." + ext)

    def capture(self, ext, data):
        path = self.path(ext)
        pin = digest(data)
        publish(path, data)
        self.captures[path.name] = pin

    def observe(self, event, sanitize):
        kind = event.get("kind")
        if kind in ("part", "result"):
            # Never persist raw notifications, plugin paths, tools or reasoning.
            text = sanitize(event.get("text", ""))
            require(type(text) is str and len(text.encode()) <= 16384)
            if kind == "part":
                self.capture("part" + str(self.parts), text)
                self.parts += 1
            else:
                self.final += 1
                usage = event.get("usage")
                if not isinstance(usage, dict):
                    usage = {}
                counters = {k: v for k, v in usage.items() if k in (
                    "input_tokens", "output_tokens", "cache_read_input_tokens",
                    "cache_creation_input_tokens") and type(v) is int and v >= 0}
                self.capture("answer" if self.final == 1 else "extra" + str(self.final),
                             dict(text=text, usage=counters, attempt=digest(self.sent), source="simulation"))
                if not text.strip() or not {"input_tokens", "output_tokens"} <= counters.keys():
                    self.issues.add("incomplete")
                if (event.get("stop") != "end_turn" or type(event.get("turns")) is not int
                        or event["turns"] != 1 or event.get("model") != self.study.model):
                    self.issues.add("completion")
        if event.get("session") != self.sent["session"]:
            self.issues.add("session")
        if kind == "init":
            self.init += 1
            try:
                require(inventory(event.get("plugins")) == self.study.reference)
            except ValueError:
                self.issues.add("inventory")
            if (event.get("model"), event.get("effort")) != (self.study.model, self.study.effort):
                self.issues.add("configuration")
            if any(event.get(k) != [] for k in ("tools", "mcp", "skills", "commands")):
                self.issues.add("capabilities")
        elif kind not in ("result", "part", "progress"):
            self.issues.add("unexpected")
        if self.init != 1 or self.final > int(kind == "result"):
            self.issues.add("sequence")

    def close(self, *, clean_exit):
        require(self.study.read(self.tag + ".sent") == self.sent)
        items = {name: self.study.read(name) for name in self.captures}
        require({name: digest(value) for name, value in items.items()} == self.captures)
        record = items.get(self.tag + ".answer")
        complete = self.final == 1 and self.parts > 0
        if complete:
            joined = "".join(items[self.tag + ".part" + str(j)] for j in range(self.parts))
            if joined.strip() != record["text"].strip():
                self.issues.add("mismatch")
        status = verdict(clean_exit, complete, self.issues)
        publish(self.path("decision"), dict(status=status, clean=clean_exit is True, complete=complete,
                                            issues=sorted(self.issues), captures=self.captures,
                                            record=digest(record), attempt=digest(self.sent)))
        return self.study.status(int(self.tag))
