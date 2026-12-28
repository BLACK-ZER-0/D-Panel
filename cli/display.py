"""Rich-powered terminal UI toolkit for the DPanel CLI.

Everything degrades to plain text when ``rich`` is not installed or stdout is
not a terminal, so pipes and ``--json`` output stay clean.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time

ACCENT = "#22d3ee"
ACCENT2 = "#a78bfa"
OK = "#4ade80"
WARN = "#fbbf24"
BAD = "#f87171"
DIM = "#94a3b8"

SPARK_CHARS = "▁▂▃▄▅▆▇█"

try:
    from rich import box
    from rich.align import Align
    from rich.columns import Columns
    from rich.console import Console, Group
    from rich.live import Live
    from rich.panel import Panel
    from rich.spinner import Spinner
    from rich.table import Table
    from rich.text import Text

    HAS_RICH = True
except ImportError:  # pragma: no cover - fallback path
    HAS_RICH = False

if HAS_RICH:
    console = Console(highlight=False, emoji=False)
    err_console = Console(stderr=True, highlight=False, emoji=False)
else:
    console = None
    err_console = None

_MARKUP_RE = re.compile(r"\[/?[a-zA-Z0-9_ =#,.()\-]+\]")


def _plain(text):
    return _MARKUP_RE.sub("", str(text))


def _anim_enabled():
    if not HAS_RICH or not console.is_terminal:
        return False
    return os.environ.get("DPANEL_NO_ANIM", "").lower() not in (
        "1",
        "true",
        "yes",
        "on",
    )


# ---------------------------------------------------------------------------
# static metadata (description + default port shown in tables)
# ---------------------------------------------------------------------------
METHOD_INFO = {
    "udp": ("random UDP datagram flood", 80),
    "tcp": ("TCP connect + payload flood", 80),
    "http": ("HTTP GET flood, random UA/XFF", 80),
    "slowloris": ("held half-open HTTP headers", 80),
    "tls": ("TLS handshake flood, random SNI/ciphers", 443),
    "dns": ("DNS query flood over UDP", 53),
    "amp": ("DNS / NTP / SNMP reflection probes", 53),
    "syn": ("raw TCP SYN flood, spoofed source", 80),
    "icmp": ("raw ICMP echo flood", 0),
}

METHOD_OPTIONS = {
    "udp": "size=1024",
    "tcp": "size=1024 timeout_ms=2000",
    "http": "paths=/a,/b timeout_ms=3000",
    "slowloris": "hold=15 timeout_ms=5000",
    "tls": "sni=example.com random_sni=false random_ciphers=true min_version=1.2 alpn=h2,http/1.1 timeout_ms=3000",
    "dns": "domain=example.com qtype=1 random_subdomain=true",
    "amp": "mode=dns|ntp|snmp domain=example.com",
    "syn": "source_ip=0.0.0.0 (Linux, root)",
    "icmp": "size=1024 (Linux, root)",
}


# ---------------------------------------------------------------------------
# formatting helpers
# ---------------------------------------------------------------------------
def human_bytes(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            if unit == "B":
                return "%d B" % int(n)
            return "%.1f %s" % (n, unit)
        n /= 1024.0
    return "%.1f TB" % n


def human_rate(bytes_per_sec):
    return human_bytes(bytes_per_sec) + "/s"


def fmt_int(n):
    return "{:,}".format(int(n or 0))


# ---------------------------------------------------------------------------
# logo / banner / splash
# ---------------------------------------------------------------------------
_LOGO = [
    "██████╗  ██████╗  █████╗ ███╗   ██╗███████╗██╗",
    "██╔══██╗ ██╔══██╗██╔══██╗████╗  ██║██╔════╝██║",
    "██║  ██║ ██████╔╝███████║██╔██╗ ██║█████╗  ██║",
    "██║  ██║ ██╔═══╝ ██╔══██║██║╚██╗██║██╔══╝  ██║",
    "██████╔╝ ██║     ██║  ██║██║ ╚████║███████╗███████╗",
    "╚═════╝  ╚═╝     ╚═╝  ╚═╝╚═╝  ╚═══╝╚══════╝╚══════╝",
]
_LOGO_COLORS = ["#22d3ee", "#2dd4bf", "#34d399", "#4ade80", "#a3e635", "#facc15"]


def logo_text():
    text = Text()
    for line, color in zip(_LOGO, _LOGO_COLORS):
        text.append(line + "\n", style="bold " + color)
    return text


def banner_panel(version, subtitle="Developer: BLACK ZERO"):
    if not HAS_RICH:
        return "DPANEL v%s — %s" % (version, subtitle)
    sub = Text()
    sub.append("Developer: ", style="bold " + ACCENT)
    sub.append("BLACK ZER0", style="bold " + ACCENT2)
    sub.append("  ·  ", style=DIM)
    sub.append("v%s" % version, style=DIM)
    body = Group(Align.center(logo_text()), Text(""), Align.center(sub))
    return Panel(body, box=box.ROUNDED, border_style=ACCENT, padding=(0, 2))


def show_banner(version, subtitle="Developer: BLACK ZERO"):
    if HAS_RICH:
        console.print(banner_panel(version, subtitle))
    else:
        print(banner_panel(version, subtitle))


def splash(version):
    """Short intro animation on interactive terminals, static banner otherwise."""
    if not _anim_enabled():
        show_banner(version)
        return

    steps = ["linking engine", "waking daemon", "loading methods"]
    total = 0.8
    t0 = time.time()
    with Live(console=console, refresh_per_second=30, transient=False) as live:
        while True:
            frac = min(1.0, (time.time() - t0) / total)
            stage = steps[min(len(steps) - 1, int(frac * len(steps)))]
            filled = int(frac * 30)
            bar = Text()
            bar.append("▰" * filled, style=ACCENT)
            bar.append("▱" * (30 - filled), style=DIM)
            bar.append("  " + stage + "…", style=DIM)

            panel = Panel(
                Group(
                    Align.center(logo_text()),
                    Text(""),
                    Align.center(
                        Text("Developer: BLACK ZERO · v%s" % version, style=DIM)
                    ),
                    Text(""),
                    Align.center(bar),
                ),
                box=box.ROUNDED,
                border_style=ACCENT,
                padding=(0, 2),
            )
            live.update(panel)
            if frac >= 1.0:
                break
            time.sleep(0.02)


# ---------------------------------------------------------------------------
# spinner / status lines
# ---------------------------------------------------------------------------
class spin:
    """Context manager: animated spinner while some work is running."""

    def __init__(self, message, spinner="dots12"):
        self.message = message
        self.spinner = spinner
        self._status = None

    def __enter__(self):
        if _anim_enabled():
            self._status = console.status(
                "[%s]%s…" % (ACCENT, self.message),
                spinner=self.spinner,
                spinner_style=ACCENT,
            )
            self._status.__enter__()
        return self

    def __exit__(self, exc_type, exc, tb):
        if self._status is not None:
            self._status.__exit__(exc_type, exc, tb)
        return False


def success(msg):
    if HAS_RICH:
        console.print(Text.assemble(("✓ ", "bold " + OK), (str(msg), "")))
    else:
        print("✓ " + str(msg))


def error(msg):
    if HAS_RICH:
        err_console.print(Text.assemble(("✗ ", "bold " + BAD), (str(msg), "")))
    else:
        print("error: " + str(msg), file=sys.stderr)


def info(msg):
    if HAS_RICH:
        console.print(Text.assemble(("ℹ ", ACCENT), (str(msg), "")))
    else:
        print("· " + str(msg))


def warn(msg):
    if HAS_RICH:
        console.print(Text.assemble(("! ", "bold " + WARN), (str(msg), "")))
    else:
        print("! " + str(msg))


# ---------------------------------------------------------------------------
# tables
# ---------------------------------------------------------------------------
def methods_table(methods):
    if not HAS_RICH:
        rows = []
        for m in methods:
            desc, port = METHOD_INFO.get(m.get("name", ""), ("", 80))
            rows.append(
                [
                    m.get("name", "?"),
                    desc,
                    str(port),
                    "yes" if m.get("needs_root") else "no",
                ]
            )
            widths = [max(len(r[i]) for r in rows) for i in range(4)]
        header = ["METHOD", "DESCRIPTION", "PORT", "ROOT"]
        lines = ["  ".join(h.ljust(widths[i]) for i, h in enumerate(header))]
        for r in rows:
            lines.append("  ".join(r[i].ljust(widths[i]) for i in range(4)))
        return "\n".join(lines)

    table = Table(
        box=box.HORIZONTALS,
        header_style="bold " + ACCENT,
        border_style=DIM,
        expand=False,
        pad_edge=False,
    )
    table.add_column("#", justify="right", style=DIM)
    table.add_column("METHOD", style="bold " + ACCENT2, no_wrap=True)
    table.add_column("DESCRIPTION", style="white")
    table.add_column("PORT", justify="right", style=ACCENT)
    table.add_column("ROOT", justify="center")

    for i, m in enumerate(methods, 1):
        name = m.get("name", "?")
        desc, port = METHOD_INFO.get(name, ("", 80))
        needs_root = bool(m.get("needs_root"))
        root_cell = (
            Text("yes", style="bold " + BAD) if needs_root else Text("—", style=DIM)
        )
        port_cell = str(port) if port else "—"
        table.add_row(str(i), name, desc, port_cell, root_cell)
    return table


def state_cell(state, animate=False):
    state = str(state)
    if state == "running":
        if animate and HAS_RICH:
            return Spinner("dots", text=Text(" running", style="bold " + OK), style=OK)
        return Text("● running", style="bold " + OK) if HAS_RICH else "running"
    if state == "done":
        return Text("✔ done", style=ACCENT) if HAS_RICH else "done"
    if state == "stopped":
        return Text("■ stopped", style=WARN) if HAS_RICH else "stopped"
    return Text(state, style=DIM) if HAS_RICH else state


def tasks_table(tasks, rates=None, animate=False):
    rates = rates or {}

    if not HAS_RICH:
        header = [
            "ID",
            "METHOD",
            "TARGET",
            "PORT",
            "STATE",
            "SENT",
            "BYTES",
            "ERRORS",
            "ELAPSED",
            "RATE",
        ]
        rows = []
        for t in tasks:
            elapsed = float(t.get("elapsed_sec") or 0.0)
            total_bytes = t.get("bytes") or 0
            rate = rates.get(t["id"])
            if rate is None:
                rate = total_bytes / elapsed if elapsed > 0 else 0
            rows.append(
                [
                    t.get("id", "?"),
                    t.get("method", "?"),
                    t.get("target", "?"),
                    str(t.get("port") or "-"),
                    t.get("state", "?"),
                    str(t.get("sent", 0)),
                    human_bytes(total_bytes),
                    str(t.get("errors", 0)),
                    "%.1fs" % elapsed,
                    human_rate(rate),
                ]
            )
        widths = [
            max([len(header[i])] + [len(r[i]) for r in rows])
            for i in range(len(header))
        ]
        lines = ["  ".join(header[i].ljust(widths[i]) for i in range(len(header)))]
        for r in rows:
            lines.append("  ".join(r[i].ljust(widths[i]) for i in range(len(header))))
        return "\n".join(lines)

    w = console.width if console is not None else 80
    narrow = w < 100
    very_narrow = w < 90
    table = Table(
        box=box.HORIZONTALS,
        header_style="bold " + ACCENT,
        border_style=DIM,
        expand=True,
        pad_edge=False,
    )
    table.add_column("ID", style="bold " + ACCENT2, no_wrap=True)
    table.add_column("METHOD", style=ACCENT, no_wrap=True)
    table.add_column("TARGET", no_wrap=True)
    if not narrow:
        table.add_column("PORT", justify="right", style=DIM)
    table.add_column("STATE", no_wrap=True)
    if not very_narrow:
        table.add_column("SENT", justify="right", no_wrap=True)
    table.add_column("BYTES", justify="right", no_wrap=True)
    if not narrow:
        table.add_column("ERR", justify="right")
        table.add_column("ELAPSED", justify="right", style=DIM, no_wrap=True)
    table.add_column("RATE", justify="right", no_wrap=True)

    for t in tasks:
        elapsed = float(t.get("elapsed_sec") or 0.0)
        total_bytes = t.get("bytes") or 0
        rate = rates.get(t["id"])
        if rate is None:
            rate = total_bytes / elapsed if elapsed > 0 else 0
        errs = t.get("errors", 0) or 0
        rate_cell = Text(human_rate(rate), style=OK if rate > 0 else DIM)
        target_text = str(t.get("target", "?"))
        if narrow:
            port = t.get("port") or 0
            if port:
                target_text = "%s:%s" % (target_text, port)
            if very_narrow:
                table.add_row(
                    str(t.get("id", "?")),
                    str(t.get("method", "?")),
                    target_text,
                    state_cell(t.get("state", "?"), animate),
                    human_bytes(total_bytes),
                    rate_cell,
                )
            else:
                table.add_row(
                    str(t.get("id", "?")),
                    str(t.get("method", "?")),
                    target_text,
                    state_cell(t.get("state", "?"), animate),
                    fmt_int(t.get("sent", 0)),
                    human_bytes(total_bytes),
                    rate_cell,
                )
        else:
            err_cell = Text(fmt_int(errs), style=BAD if errs else DIM)
            table.add_row(
                str(t.get("id", "?")),
                str(t.get("method", "?")),
                target_text,
                str(t.get("port") or "-"),
                state_cell(t.get("state", "?"), animate),
                fmt_int(t.get("sent", 0)),
                human_bytes(total_bytes),
                err_cell,
                "%.1fs" % elapsed,
                rate_cell,
            )
    return table


def summary_panel(tasks, rates=None):
    rates = rates or {}
    running = sum(1 for t in tasks if t.get("state") == "running")
    total = len(tasks)
    sent = sum(t.get("sent", 0) or 0 for t in tasks)
    bytes_ = sum(t.get("bytes", 0) or 0 for t in tasks)
    errors = sum(t.get("errors", 0) or 0 for t in tasks)
    rate = sum(rates.get(t.get("id"), 0.0) for t in tasks)

    if not HAS_RICH:
        return "tasks %d (running %d) · sent %s · traffic %s · errors %s · rate %s" % (
            total,
            running,
            fmt_int(sent),
            human_bytes(bytes_),
            fmt_int(errors),
            human_rate(rate),
        )

    grid = Table.grid(padding=(0, 4), expand=True)
    for _ in range(5):
        grid.add_column(justify="center")

    def cell(label, value, color):
        t = Text()
        t.append(label + "\n", style=DIM)
        t.append(value, style="bold " + color)
        return t

    grid.add_row(
        cell("TASKS", str(total), "white"),
        cell("RUNNING", str(running), OK if running else DIM),
        cell("SENT", fmt_int(sent), ACCENT),
        cell("TRAFFIC", human_bytes(bytes_), ACCENT2),
        cell("ERRORS", fmt_int(errors), BAD if errors else DIM),
    )
    return Panel(grid, box=box.ROUNDED, border_style=DIM, padding=(0, 1))


def task_launched_panel(
    task_id, method, target, port, threads, duration, rate, options
):
    desc, _ = METHOD_INFO.get(str(method).lower(), ("", 0))
    dur_text = "%ds" % duration if duration > 0 else "until stopped"
    rate_text = "%d/s" % rate if rate > 0 else "unlimited"
    opt_text = json.dumps(options) if options else "—"

    if not HAS_RICH:
        return (
            "started task %s (%s -> %s:%s threads=%d duration=%s rate=%s options=%s)"
            % (task_id, method, target, port, threads, dur_text, rate_text, opt_text)
        )

    grid = Table.grid(padding=(0, 2))
    grid.add_column(style=DIM, justify="right", no_wrap=True)
    grid.add_column(style="bold white")
    grid.add_row("task", task_id)
    grid.add_row("method", "%s [dim]%s[/]" % (method, ("— " + desc) if desc else ""))
    grid.add_row("target", "%s:%s" % (target, port))
    grid.add_row("threads", str(threads))
    grid.add_row("duration", dur_text)
    grid.add_row("rate", rate_text)
    grid.add_row("options", opt_text)
    return Panel(
        grid,
        title="[bold %s] ◈ TASK LAUNCHED [/]" % OK,
        border_style=OK,
        box=box.ROUNDED,
        expand=False,
        padding=(0, 2),
    )


# ---------------------------------------------------------------------------
# live dashboard (for `watch`)
# ---------------------------------------------------------------------------
def sparkline_text(values, width=56):
    """Return a coloured Unicode sparkline Text for the given samples."""
    vals = list(values)[-width:] if values else []
    if not HAS_RICH:
        return "".join(SPARK_CHARS[min(7, int(v > 0) * 7)] for v in vals)
    text = Text()
    if not vals:
        return text
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    for v in vals:
        lvl = (v - lo) / span
        idx = min(len(SPARK_CHARS) - 1, int(round(lvl * (len(SPARK_CHARS) - 1))))
        ch = SPARK_CHARS[idx]
        if lvl >= 0.8:
            color = BAD
        elif lvl >= 0.55:
            color = WARN
        elif lvl > 0.05:
            color = OK
        else:
            color = ACCENT
        text.append(ch, style=color)
    pad = width - len(vals)
    if pad > 0:
        text.append(" " * pad, style=DIM)
    return text


def dashboard_render(tasks, rates, history, elapsed, peak, interval, version=""):
    """Build the full renderable used inside the Live loop of `watch`."""
    rates = rates or {}
    running = sum(1 for t in tasks if t.get("state") == "running")
    total_rate = sum(
        rates.get(t.get("id"), 0.0) for t in tasks if t.get("state") == "running"
    )
    sent = sum(t.get("sent", 0) or 0 for t in tasks)
    errors = sum(t.get("errors", 0) or 0 for t in tasks)

    if not HAS_RICH:
        lines = [
            "DPANEL live — %s  active=%d rate=%s peak=%s"
            % (
                time.strftime("%H:%M:%S"),
                running,
                human_rate(total_rate),
                human_rate(peak),
            )
        ]
        lines.append(tasks_table(tasks, rates))
        return "\n".join(lines)

    header = Table.grid(expand=True)
    header.add_column(justify="left")
    header.add_column(justify="right")
    left_parts = [
        Text.assemble(("◉ ", "bold " + ACCENT), ("DPANEL LIVE", "bold " + ACCENT))
    ]
    if running:
        left_parts.append(
            Spinner(
                "dots", text=Text(" %d active" % running, style="bold " + OK), style=OK
            )
        )
    else:
        left_parts.append(Text("  %d active" % running, style=DIM))
    left = Columns(left_parts, padding=(0, 1), expand=False)
    w = console.width if console is not None else 80
    if w >= 96:
        right = Text.assemble(
            (time.strftime("%H:%M:%S"), "bold white"),
            ("  ·  ", DIM),
            ("%.1fs elapsed" % elapsed, DIM),
            ("  ·  ", DIM),
            ("refresh %.1fs" % interval, DIM),
        )
    else:
        right = Text.assemble(
            (time.strftime("%H:%M:%S"), "bold white"),
            ("  ·  ", DIM),
            ("%.1fs" % elapsed, DIM),
        )
    header.add_row(left, right)

    body = [header]
    if tasks:
        body.append(tasks_table(tasks, rates, animate=True))
    else:
        body.append(
            Text("  no tasks yet — start one with: start <method> <target>", style=DIM)
        )

    spark_w = max(12, min(56, ((console.width if console else 80) - 56)))
    spark = Text()
    spark.append("throughput  ", style=DIM)
    spark.append_text(sparkline_text(history, width=spark_w))
    spark.append("   ", "")
    spark.append(
        human_rate(total_rate), style="bold " + (OK if total_rate > 0 else DIM)
    )
    spark.append("   peak ", style=DIM)
    spark.append(human_rate(peak), style=ACCENT2)

    totals = Text.assemble(
        ("sent ", DIM),
        (fmt_int(sent), ACCENT),
        ("   errors ", DIM),
        (fmt_int(errors), BAD if errors else DIM),
        ("   uptime ", DIM),
        ("%.1fs" % elapsed, ACCENT2),
    )

    body.append(Text(""))
    body.append(spark)
    body.append(totals)

    footer = Text.assemble(
        ("Ctrl+C", "bold " + ACCENT2),
        (" to exit the dashboard · the tasks keep running", DIM),
    )
    body.append(footer)

    title = " [bold %s]◈ DPANEL DASHBOARD[/] " % ACCENT
    if version:
        title = " [bold %s]◈ DPANEL DASHBOARD[/] [%s]v%s[/] " % (ACCENT, DIM, version)
    return Panel(Group(*body), box=box.ROUNDED, border_style=ACCENT, title=title)


# ---------------------------------------------------------------------------
# interactive shell helpers
# ---------------------------------------------------------------------------
_HELP_ROWS = [
    ("methods", "list every attack method with description and default port"),
    (
        "start <method> <target> [opts]",
        "launch a task: -p port  -t threads  -d seconds  -r rate  --opt k=v",
    ),
    ("status", "snapshot table of all tasks"),
    ("watch [interval]", "live animated dashboard (Ctrl+C exits)"),
    ("stop <id | all>", "stop one task or every running task"),
    ("shutdown", "stop all tasks and terminate the engine daemon"),
    ("build", "rebuild the Go engine binary"),
    ("version", "show CLI and engine versions"),
    ("clear", "clear the screen"),
    ("help / ?", "this panel"),
    ("exit / q", "leave the shell"),
]


def help_panel(version=""):
    if not HAS_RICH:
        lines = ["Commands:"]
        for cmd, desc in _HELP_ROWS:
            lines.append("  %-32s %s" % (cmd, desc))
        lines.append("")
        lines.append("Method options (--opt):")
        for name, opts in METHOD_OPTIONS.items():
            lines.append("  %-10s %s" % (name, opts))
        return "\n".join(lines)

    table = Table.grid(padding=(0, 2))
    table.add_column(style="bold " + ACCENT2, no_wrap=True)
    table.add_column(style="white")

    table.add_row(
        Text("COMMAND", style="bold " + ACCENT),
        Text("WHAT IT DOES", style="bold " + ACCENT),
    )
    table.add_row(Text("─" * 30, style=DIM), Text("─" * 58, style=DIM))
    for cmd, desc in _HELP_ROWS:
        table.add_row(cmd, desc)

    opt_table = Table.grid(padding=(0, 2))
    opt_table.add_column(style="bold " + ACCENT2, no_wrap=True)
    opt_table.add_column(style=DIM)
    for name, opts in METHOD_OPTIONS.items():
        opt_table.add_row(name, opts)

    body = Group(
        table,
        Text(""),
        Text("Method options (--opt KEY=VALUE)", style="bold " + ACCENT),
        opt_table,
        Text(""),
        Text("Examples:  start http 127.0.0.1 -p 8080 -t 8 -d 30 -r 200", style=DIM),
        Text(
            "           start tls example.com -t 16 -d 30 --opt random_sni=true",
            style=DIM,
        ),
    )
    title = " ◈ HELP " + ("v" + version + " " if version else "")
    return Panel(
        body, box=box.ROUNDED, border_style=ACCENT2, title=title, padding=(0, 2)
    )


def prompt_label():
    if HAS_RICH:
        return "[bold %s] ◈ dpanel[/] [%s]❯[/] " % (ACCENT, DIM)
    return " ◈ dpanel > "


def version_panel(cli_version, engine_version):
    if not HAS_RICH:
        return "DPanel CLI %s  ·  dengine %s" % (cli_version, engine_version)
    grid = Table.grid(padding=(0, 3))
    grid.add_column(style=DIM, justify="right")
    grid.add_column(style="bold white")
    grid.add_row("CLI", "dpanel v%s" % cli_version)
    grid.add_row("engine", "dengine  v%s" % engine_version)
    grid.add_row("ui", "rich %s" % ("enabled" if HAS_RICH else "not installed"))
    return Panel(
        grid, box=box.ROUNDED, border_style=ACCENT, expand=False, padding=(0, 2)
    )


def no_tasks_panel():
    if not HAS_RICH:
        return "no tasks yet"
    return Panel(
        Group(
            Text("no tasks yet", style="bold white"),
            Text(
                "start one with:  start <method> <target> [-p port] [-t threads] [-d sec] [-r rate]",
                style=DIM,
            ),
        ),
        box=box.ROUNDED,
        border_style=DIM,
        padding=(0, 2),
    )
