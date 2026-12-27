import tempfile
import unittest
from pathlib import Path

from continuity_lab import Study, digest, inventory


class Journal(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.plugins = [dict(name=n, path="builtin", source=n+"@builtin") for n in ("one", "two")]
        self.plan = dict(model="fixture", effort="low", fixture=True, hooks="disabled",
                         provider="loopback", tools=[], mcp=[])
        self.study = self.reopen()
        self.init = dict(kind="init", session=digest("s"), model="fixture", effort="low",
                         plugins=self.plugins[::-1], commands=[], tools=[], mcp=[], skills=[])
        self.last = dict(kind="result", session=digest("s"), stop="end_turn", model="fixture",
                         turns=1, text="reply", usage={"input_tokens": 1, "output_tokens": 2})

    def reopen(self):
        return Study(self.root, ["alpha", "beta"], inventory(self.plugins), "fixture", "low")

    def send(self):
        return self.study.start(0, "alpha", "s", self.plan)

    def test_preflight_refuses_before_reservation(self):
        for config in [dict(provider="offline-error"), dict(effort="high"), dict(model="fallback"),
                       dict(hooks="active"), dict(tools=["shell"]), dict(mcp=["server"]), dict(fixture=1)]:
            with self.assertRaises(ValueError):
                self.study.start(0, "alpha", "s", dict(self.plan, **config))
        self.assertEqual(self.study.status(0), "unused")

    def test_normalization_and_ceiling(self):
        r = self.send()
        for e in [self.init, dict(kind="part", session=digest("s"), text="reply"), self.last]:
            r.observe(e, str)
        self.assertEqual(r.close(clean_exit=True), "simulated-ok")
        self.assertEqual(self.reopen().status(0), "simulated-ok")
        with self.assertRaises(ValueError):
            self.study.start(1, "beta", "s", self.plan)
        with self.assertRaises(ValueError):
            self.study.start(2, "beta", "different", self.plan)
        with self.assertRaises(ValueError):
            self.send()
        self.assertEqual(self.study.read("0.answer")["source"], "simulation")

    def test_answer_survives_crash_before_grade(self):
        r = self.send()
        r.observe(dict(self.init, plugins=[]), str)
        r.observe(self.last, str)
        self.assertEqual(self.reopen().read("0.answer")["text"], "reply")
        self.assertEqual(self.reopen().status(0), "inconclusive")
        with self.assertRaises(ValueError):
            self.send()

    def test_timeout_and_partial_do_not_replay(self):
        r = self.send()
        r.observe(self.init, str)
        r.observe(dict(kind="part", session=digest("s"), text="partial"), str)
        self.assertEqual(r.close(clean_exit=False), "inconclusive")
        self.assertEqual(self.reopen().read("0.part0"), "partial")
        with self.assertRaises(ValueError):
            self.send()
        with self.assertRaises(ValueError):
            self.study.start(1, "beta", "next", self.plan)

    def test_preserve_before_invalidating(self):
        for change in (dict(plugins=[]), dict(plugins=self.plugins*2), dict(plugins=self.plugins[:1]),
                       dict(plugins=[dict(self.plugins[0], path="external"), self.plugins[1]]),
                       dict(skills=["unknown"]), dict(tools=["read"]), dict(effort="high"),
                       dict(model="fallback"), dict(session=digest("other"))):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as tmp:
                self.root = Path(tmp).resolve()
                self.study = self.reopen()
                r = self.send()
                for e in [dict(self.init, **change), dict(kind="part", session=digest("s"), text="reply"), self.last]:
                    r.observe(e, str)
                self.assertEqual(r.close(clean_exit=True), "invalid")
                self.assertEqual(self.reopen().read("0.answer")["text"], "reply")

    def test_journal_integrity(self):
        for field in ("sent", "answer", "part0"):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as tmp:
                self.root = Path(tmp).resolve()
                self.study = self.reopen()
                r = self.send()
                for e in [self.init, dict(kind="part", session=digest("s"), text="reply"), self.last]:
                    r.observe(e, str)
                p = self.root / ("0." + field)
                if field == "answer":
                    p.write_bytes(p.read_bytes().replace(b'"input_tokens": 1', b'"input_tokens": 7'))
                    with self.assertRaises(ValueError):
                        r.close(clean_exit=True)
                else:
                    r.close(clean_exit=True)
                    p.unlink()
                    with self.assertRaises(ValueError):
                        self.reopen().status(0)
                with self.assertRaises(ValueError):
                    self.send()

    def test_bad_exit_cannot_be_upgraded_by_rewriting_status(self):
        r = self.send()
        for e in [self.init, dict(kind="part", session=digest("s"), text="reply"), self.last]:
            r.observe(e, str)
        self.assertEqual(r.close(clean_exit=False), "inconclusive")
        status = self.root / "0.decision"
        status.write_bytes(status.read_bytes().replace(b"inconclusive", b"simulated-ok"))
        with self.assertRaises(ValueError):
            self.reopen().start(1, "beta", "next", self.plan)

    def test_unexpected_and_tools(self):
        for kind in ("notification", "auth_error", "retry", "tool_use", "hook", "init"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                self.root = Path(tmp).resolve()
                self.study = self.reopen()
                r = self.send()
                for e in [self.init, dict(kind=kind, session=digest("s")),
                          dict(kind="part", session=digest("s"), text="reply"), self.last]:
                    r.observe(e, str)
                self.assertEqual(r.close(clean_exit=True), "invalid")
