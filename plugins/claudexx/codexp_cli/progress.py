"""Private stderr progress and wall-clock instrumentation for codexp."""

from collections import Counter
import contextlib
import os
import shutil
import sys
import threading
import time

from .platform_paths import peak_process_rss

CLOCK = time.perf_counter_ns
OMISSIONS = {
    "metadado fora da conversa": "metadata outside the conversation",
    "registro de outro UUID": "records from another UUID",
    "subagente ou cadeia lateral": "subagent or side-chain records",
    "mensagem interna": "internal messages",
    "mensagem sem conteúdo elegível": "messages with no eligible content",
    "registro não elegível": "ineligible records",
    "linha JSON inválida": "invalid JSON lines",
    "última linha ainda não confirmada": "incomplete final line",
    "bloco privado, anexo ou tipo não elegível": "private blocks, attachments or unsupported types",
    "bloco privado ou credencial": "private or credential blocks",
    "credencial reconhecida": "recognized credentials",
    "campo sensível": "sensitive fields",
    "operação sensível": "sensitive operations",
    "resultado de ferramenta sem origem segura": "tool results without a verified safe source",
}


def elapsed(ns):
    seconds = ns / 1e9
    if seconds < 60:
        return f"{seconds:.2f}s"
    if seconds < 3600:
        return f"{int(seconds) // 60:02d}:{int(seconds) % 60:02d}"
    return f"{int(seconds) // 3600}:{int(seconds) // 60 % 60:02d}:{int(seconds) % 60:02d}"


def size_text(value):
    count = float(value)
    for unit in ("B", "MB", "GB", "TB"):
        if unit == "B" and count < 10_000:
            return f"{int(count):,} B"
        if unit == "B":
            count /= 1_000_000
            continue
        if count < 1_000 or unit == "TB":
            return f"{count:,.1f} {unit}"
        count /= 1_000
    return f"{value:,} B"


def peak_rss():
    return peak_process_rss()


class Progress:
    """One renderer; all processing and SQLite activity stay on the main thread."""

    def __init__(self, mode="standard", *, quiet=False, verbose=False, timings=False, stream=None, on_update=None):
        self.mode = mode.upper()
        self.quiet = quiet
        self.verbose = verbose
        self.timings = timings
        self.stream = sys.stderr if stream is None else stream
        self.tty = self.stream.isatty() and os.environ.get("TERM", "") not in ("", "dumb")
        self.live = self.tty and not quiet
        self.color = self.live and "NO_COLOR" not in os.environ
        try:
            "✓○⚠✗⠋█░".encode(self.stream.encoding or "ascii")
            self.unicode = True
        except (UnicodeError, LookupError):
            self.unicode = False
        self.started = CLOCK()
        self.current = "Starting transfer"
        self.phase_started = self.started
        self.recent = []
        self.pending = []
        self.timers = Counter()
        self.stage_totals = Counter()
        self.counts = Counter()
        self.latest = {}
        self.last_scan = {}
        self.previous_flow = None
        self.speed = 0.0
        self.record_rate = 0.0
        self.visible = 0
        self.stop_event = threading.Event()
        self.lock = threading.RLock()
        self.worker = None
        self.finished = False
        self.failure = None
        self.notices = []
        self.on_update = on_update if not quiet else None
        self.last_update = 0

    def __enter__(self):
        if self.live:
            self.stream.write("\x1b[?25l")
            self.draw()
            self.worker = threading.Thread(target=self.refresh, name="codexp-progress", daemon=True)
            self.worker.start()
        elif not self.quiet:
            self.write(f"Claude Code -> Codex Transfer  |  {self.mode}")
            self.write("Starting transfer...")
        return self

    def __exit__(self, fault, *_):
        if fault is not None and not self.finished:
            self.failure = (self.current, dict(self.latest or self.last_scan), CLOCK())
        self.close()

    def write(self, line):
        if not self.unicode:
            line = line.encode("ascii", "replace").decode("ascii")
        self.stream.write(line + "\n")
        self.stream.flush()

    def notice(self, text, *, warning=False):
        self.notices.append((text, warning))

    def symbol(self, which):
        symbols = {
            "done": ("✓", "[ok]", "32"), "pending": ("○", "o", "90"),
            "warning": ("⚠", "!", "33"), "error": ("✗", "x", "31"),
        }
        icon, ascii_icon, color = symbols[which]
        result = icon if self.unicode else ascii_icon
        return f"\x1b[{color}m{result}\x1b[0m" if self.color else result

    def stage(self, name, *, total=None, pending=()):
        with self.lock:
            self.complete()
            self.current = name
            self.phase_started = CLOCK()
            self.pending = list(pending)
            self.latest = {} if total is None else {"bytes": 0, "total": total, "records": 0}
            self.previous_flow = None
            self.speed = 0.0
            self.record_rate = 0.0
            self.notify(force=True)
        if not self.tty and not self.quiet and (self.verbose or name == "Waiting for the session lock"):
            self.write(f"  {name}...")

    def complete(self):
        if self.current is None:
            return
        now = CLOCK()
        self.stage_totals[self.current] += now - self.phase_started
        self.recent.append((self.current, now - self.phase_started))
        if self.latest:
            self.last_scan = dict(self.latest)
        self.current = None

    def update(self, **fields):
        with self.lock:
            self.latest.update(fields)
            self.notify()

    def notify(self, *, force=False):
        if not self.on_update:
            return
        now = CLOCK()
        if not force and now - self.last_update < 250_000_000:
            return
        self.last_update = now
        message = self.current or "Preparing transfer"
        total = self.latest.get("total")
        if total:
            done = min(self.latest.get("bytes", 0), total)
            message += f" — {done / total:.0%} of stage ({size_text(done)} / {size_text(total)})"
        self.on_update(message)

    def add_time(self, name, ns):
        self.timers[name] += ns

    @contextlib.contextmanager
    def measure(self, name):
        start = CLOCK()
        try:
            yield
        finally:
            self.add_time(name, CLOCK() - start)

    def refresh(self):
        while not self.stop_event.wait(1 / 6):
            with self.lock:
                try:
                    self.draw()
                except (OSError, UnicodeError):
                    return

    def clear(self):
        if self.visible:
            self.stream.write(f"\x1b[{self.visible}F\x1b[J")
            self.visible = 0

    def draw(self):
        if self.current is None:
            return
        try:
            columns = os.get_terminal_size(self.stream.fileno()).columns
        except (OSError, ValueError):
            columns = shutil.get_terminal_size((80, 24)).columns
        width = max(10, columns - 1)
        now = CLOCK()
        phase = now - self.phase_started
        spinner = ("⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏" if self.unicode else "|/-\\")
        mark = spinner[(phase // 166_666_666) % len(spinner)]
        arrow = "→" if self.unicode else "->"
        lines = [f"Claude Code {arrow} Codex Transfer  |  {self.mode}"]
        for title, duration in self.recent[-3:]:
            label = f"{title}  {elapsed(duration)}"[:max(1, width - 5)]
            lines.append(f"{self.symbol('done')} {label}")
        lines.append(f"{mark} {self.current}  {elapsed(phase)}")
        metrics = self.latest
        total = metrics.get("total")
        if total:
            done = min(metrics.get("bytes", 0), total)
            ratio = done / total
            bar_size = max(4, min(34, width - 20))
            used = int(bar_size * ratio)
            bar = ("█" * used + "░" * (bar_size - used) if self.unicode
                   else "#" * used + "-" * (bar_size - used))
            lines.append(f"  [{bar}] {ratio:5.1%} of stage")
            lines.append(f"  Read {size_text(done)} / {size_text(total)}")
            records = metrics.get("records", 0)
            prior = self.previous_flow
            if prior is not None and now - prior[0] >= 100_000_000:
                period = (now - prior[0]) / 1e9
                byte_rate = (done - prior[1]) / period
                row_rate = (records - prior[2]) / period
                self.speed = self.speed * 0.75 + byte_rate * 0.25 if self.speed else byte_rate
                self.record_rate = self.record_rate * 0.75 + row_rate * 0.25 if self.record_rate else row_rate
            self.previous_flow = now, done, records
            if "identified" in metrics:
                counts = (f"  {records:,} records  |  {metrics['identified']:,} found  |  "
                          f"{metrics['preserved']:,} kept  |  {metrics['discarded']:,} skipped")
                lines.append(counts)
            if self.speed > 0 and done < total and phase > 400_000_000:
                remaining = (total - done) / self.speed
                flow = f"  {self.speed / 1e6:.2f} MB/s  |  {self.record_rate:,.0f} records/s"
                lines.append(flow)
                lines.append(f"  ETA ~{elapsed(remaining * 1e9)}")
        for label in self.pending[:3]:
            lines.append(f"{self.symbol('pending')} {label[:max(1, width - 3)]}")
        self.clear()
        for line in lines:
            self.stream.write((line if "\x1b[" in line else line[:width]) + "\n")
        self.visible = len(lines)
        self.stream.flush()

    def close(self):
        self.stop_event.set()
        if self.worker:
            self.worker.join(timeout=1)
        with self.lock:
            if self.live:
                self.clear()
                self.stream.write("\x1b[?25h")
                self.stream.flush()
                self.live = False

    def report_error(self, reason, *, interrupted=False):
        phase, metrics, finished = self.failure or (self.current, self.latest, CLOCK())
        self.write(f"{self.symbol('error')} {'Interrupted' if interrupted else 'Transfer failed'}"
                   f" during {phase or 'preparation'} ({elapsed(finished - self.started)})")
        total = metrics.get("total")
        if total:
            self.write(f"  Stage progress  {size_text(metrics.get('bytes', 0))} / {size_text(total)}")
        if reason:
            self.write(f"  Reason  {reason}")
        if interrupted and not self.counts.get("injection_pending"):
            self.write("  Recovery  Run the same command to continue from committed state.")
        elif self.counts.get("injection_pending"):
            self.write("  Recovery  Injection confirmation is pending. The launcher will block a duplicate.")
        elif self.counts.get("archive_exists"):
            self.write("  Recovery  The private archive remains available. Retry after resolving the error.")
        if self.timings:
            self.breakdown(finished - self.started)

    def finish(self, report, *, archived, context=None, bound=None, known=True, launching=True):
        self.finished = True
        self.close()
        self.complete()
        if self.quiet and not self.timings and (known or bound is None) and not self.notices:
            return
        wall = CLOCK() - self.started
        if not self.quiet:
            self.write(f"{self.symbol('done')} Transfer ready  |  {self.mode}")
            self.write(f"  Original JSONL    {size_text(report['source_bytes'])}")
            self.write(f"  Private archive   {size_text(archived)}  |  {report['preserved']:,} records available on demand")
            if "records" in report:
                self.write(f"  Records           {report['records']:,} scanned in source  |  "
                           f"{report['identified']:,} messages found  |  "
                           f"{report['records'] - report['preserved']:,} records skipped")
            if self.counts.get("scanned_bytes") or self.counts.get("verified_bytes"):
                self.write(f"  This run          {size_text(self.counts['scanned_bytes'])} parsed  |  "
                           f"{size_text(self.counts['verified_bytes'])} verified by hash")
            if self.counts.get("full_fallback"):
                self.write("  Archive update    Full scan needed to validate the previous revision")
            elif self.counts.get("reused_bytes"):
                self.write(f"  Archive reuse     Verified {size_text(self.counts['reused_bytes'])} prefix without re-parsing")
            if context is None:
                self.write("  Codex context     Existing context reused")
            else:
                count, tokens = context
                self.write(f"  Codex context     {count:,} new excerpts  |  ~{tokens:,} input tokens estimated")
                eligible = self.counts.get("context_records_eligible", 0)
                self.write(f"  Eligible records  {eligible:,} for this selection")
                self.write(f"  UTF-8 input       {self.counts['context_text_bytes']:,}"
                           f" / {self.counts['context_byte_limit']:,} bytes")
                if self.verbose:
                    self.write(f"  Selection        {self.counts['context_candidates']:,} ranked candidates"
                               f" from {self.counts['context_records_eligible']:,} eligible records")
                    self.write(f"  Selection budget {self.counts['context_input_used_bytes']:,}"
                               f" / {self.counts['context_input_budget_bytes']:,} UTF-8 bytes")
            if bound is not None and known:
                self.write(f"  Local budget      {bound:,} tokens (conservative byte guard also applied)")
                if self.counts["model_window"]:
                    self.write(f"  Model window      {self.counts['model_window']:,} tokens")
                if self.counts["auto_compact_limit"]:
                    self.write(f"  Auto-compaction   {self.counts['auto_compact_limit']:,} tokens")
            peak = peak_rss()
            memory = f"  |  peak Python RSS {size_text(peak)}" if peak else ""
            self.write(f"  Preparation      {elapsed(wall)}{memory}")
            for name, count in report.get("omissions", {}).items():
                if self.verbose:
                    self.write(f"  Omitted          {count:>8,}  {OMISSIONS.get(name, name)}")
        if bound is not None and not known:
            self.write(f"{self.symbol('warning')} Model context window unavailable. "
                       f"Applied conservative limit of {bound:,} tokens.")
        for text, warning in self.notices:
            if warning or not self.quiet:
                self.write(f"{self.symbol('warning') if warning else ' '} {text}")
        if self.timings:
            self.breakdown(wall)
        if launching and not self.quiet:
            self.write("Launching Codex...")

    def breakdown(self, wall):
        self.write("\nPerformance breakdown (exclusive wall time)")
        named = sum(self.timers.values())
        for name, duration in sorted(self.timers.items(), key=lambda pair: pair[1], reverse=True):
            self.write(f"  {name:<30} {elapsed(duration):>9}  {duration / max(1, wall):6.1%}")
        if named < wall:
            self.write(f"  {'Other preparation':<30} {elapsed(wall - named):>9}  {(wall - named) / max(1, wall):6.1%}")
        self.write(f"  {'Total preparation':<30} {elapsed(wall):>9}")
        if self.timers:
            name = max(self.timers, key=self.timers.get)
            self.write(f"  Bottleneck: {name} ({self.timers[name] / max(1, wall):.1%})")
        size = self.counts["scanned_bytes"]
        duration = self.stage_totals["Processing history"] + self.stage_totals["Processing new records"]
        if size and duration:
            seconds = duration / 1e9
            self.write(f"  Parse throughput: {size / 1e6 / seconds:.2f} MB/s, "
                       f"{self.counts['scanned_records'] / seconds:,.0f} records/s")
        self.write(f"  Source reads: {self.counts['full_reads']} complete passes; "
                   f"{self.counts['partial_reads']} partial passes")
        if self.verbose:
            self.write("  Stage wall time (includes substeps)")
            for stage, ns in self.stage_totals.items():
                self.write(f"    {stage:<29} {elapsed(ns):>9}")
