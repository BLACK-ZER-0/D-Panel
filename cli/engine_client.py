"""Client for the Go dengine engine.

By default the CLI talks to a long-lived dengine daemon listening on loopback
TCP (state in ``.dpanel/engine.json``), so tasks started by one CLI command
keep running and are visible to the next one. If no daemon is running, one is
spawned and detached automatically.

``ephemeral=True`` instead spawns a child just for this client session, wired
over stdin/stdout; everything stops when the client closes.

Protocol (newline-delimited JSON, one connection per client)::

    -> {"id": 1, "action": "start", "method": "udp", "target": "1.2.3.4", ...}
    <- {"id": 1, "ok": true, "task_id": "t-1"}
"""

from __future__ import annotations

import json
import os
import platform
import queue
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_DIR = os.path.join(PROJECT_ROOT, ".dpanel")
STATE_FILE = os.path.join(STATE_DIR, "engine.json")


class EngineError(RuntimeError):
    """Raised when the engine cannot be started or reports an error."""


def _exe_name() -> str:
    return "dengine.exe" if os.name == "nt" else "dengine"


def _platform_tag() -> str:
    sysname = {"linux": "linux", "darwin": "darwin", "win32": "windows"}.get(
        sys.platform, sys.platform
    )
    machine = platform.machine().lower()
    arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(
        machine, machine
    )
    return "%s-%s" % (sysname, arch)


def default_binary_path() -> str:
    """Where build_engine writes and find_engine_binary looks first."""
    return os.path.join(PROJECT_ROOT, "bin", _platform_tag(), _exe_name())


def find_engine_binary():
    """Return the path of an existing dengine binary, or None."""
    for path in (
        default_binary_path(),
        os.path.join(PROJECT_ROOT, "engine", _exe_name()),
        os.path.join(PROJECT_ROOT, _exe_name()),
    ):
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return shutil.which("dengine")


def build_engine(out_path=None) -> str:
    """Build ./cmd/dengine with the Go toolchain and return the binary path."""
    go = shutil.which("go")
    if not go:
        raise EngineError(
            "Go toolchain not found in PATH. Install Go 1.22+ or provide a "
            "prebuilt binary via --engine / DENGINE_BIN."
        )
    src = os.path.join(PROJECT_ROOT, "engine")
    if not os.path.isdir(src):
        raise EngineError("engine source directory not found: %s" % src)

    out = out_path or default_binary_path()
    os.makedirs(os.path.dirname(out), exist_ok=True)
    proc = subprocess.run(
        [go, "build", "-o", out, "./cmd/dengine"],
        cwd=src,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0 or not os.path.isfile(out):
        detail = (proc.stderr or proc.stdout or "").strip()
        raise EngineError("go build failed:\n%s" % detail)
    return out


class EngineClient:
    """Request/response client for one dengine engine (daemon or child)."""

    def __init__(self, engine_bin=None, auto_build=True, log_path=None, ephemeral=False):
        self.log_path = log_path or os.path.join(PROJECT_ROOT, "engine.log")
        self.ephemeral = ephemeral
        self.engine_bin = engine_bin or os.environ.get("DENGINE_BIN") or find_engine_binary()
        if not self.engine_bin:
            if not auto_build:
                raise EngineError(
                    "dengine binary not found. Run `ddos_cli.py build` or set DENGINE_BIN."
                )
            self.engine_bin = build_engine()

        self.proc = None
        self._daemon_proc = None
        self._sock = None
        self._reader = None
        self._writer = None
        self._token = None
        self._seq = 0
        self._lock = threading.Lock()
        self._pending = {}

    # -- lifecycle ---------------------------------------------------------
    def start(self):
        """Connect to a running engine, or start one if needed."""
        if self._writer is not None or self._sock is not None:
            return self

        if self.ephemeral:
            self._start_stdio()
            self.request("ping", timeout=10)
            return self

        state = self._read_state()
        if state:
            try:
                self._attach(state["addr"], state.get("token"))
                self.request("ping", timeout=5)
                return self
            except (OSError, ValueError, EngineError):
                self._close_transport()

        self._spawn_daemon()
        self.request("ping", timeout=10)
        return self

    def close(self):
        """Close the client. In daemon mode the engine keeps running."""
        if self.ephemeral:
            proc = self.proc
            if proc is not None and proc.poll() is None:
                try:
                    self.request("shutdown", timeout=5)
                except EngineError:
                    pass
            if proc is not None:
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        try:
                            proc.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            pass
            self.proc = None
        self._close_transport()

    def _close_transport(self):
        if self._sock is not None:
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self._sock.close()
            except OSError:
                pass
        for obj in (self._writer, self._reader):
            if obj is not None:
                try:
                    obj.close()
                except OSError:
                    pass
        self._sock = None
        self._writer = None
        self._reader = None
        self._token = None

    # -- ephemeral (stdio child) ------------------------------------------
    def _start_stdio(self):
        try:
            proc = subprocess.Popen(
                [self.engine_bin],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        except OSError as exc:
            raise EngineError("cannot start engine %s: %s" % (self.engine_bin, exc))
        self.proc = proc
        self._reader = proc.stdout
        self._writer = proc.stdin
        threading.Thread(
            target=self._read_stream, args=(proc.stdout,), name="engine-stdout", daemon=True
        ).start()
        threading.Thread(
            target=self._read_stderr, args=(proc,), name="engine-stderr", daemon=True
        ).start()

    # -- daemon (loopback TCP) --------------------------------------------
    def _read_state(self):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if data.get("addr"):
                return data
        except (OSError, ValueError):
            pass
        return None

    def _attach(self, addr, token):
        host, _, port = addr.rpartition(":")
        host = host.strip("[]") or "127.0.0.1"
        sock = socket.create_connection((host, int(port)), timeout=3)
        sock.settimeout(None)
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        self._sock = sock
        self._token = token
        self._reader = None
        self._writer = None
        threading.Thread(
            target=self._read_socket, args=(sock,), name="engine-reader", daemon=True
        ).start()

    def _spawn_daemon(self):
        os.makedirs(STATE_DIR, exist_ok=True)
        token = secrets.token_hex(16)
        announce = os.path.join(STATE_DIR, "announce-%d.json" % os.getpid())
        try:
            os.remove(announce)
        except OSError:
            pass

        args = [
            self.engine_bin,
            "-listen", "127.0.0.1:0",
            "-token", token,
            "-announce", announce,
        ]
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
                subprocess, "CREATE_NEW_PROCESS_GROUP", 0
            )
        else:
            kwargs["start_new_session"] = True

        log = open(self.log_path, "a", encoding="utf-8")
        try:
            proc = subprocess.Popen(
                args, stdin=subprocess.DEVNULL, stdout=log, stderr=log, **kwargs
            )
        except OSError as exc:
            raise EngineError("cannot start engine %s: %s" % (self.engine_bin, exc))
        finally:
            log.close()

        deadline = time.time() + 8
        info = None
        while time.time() < deadline:
            if os.path.isfile(announce):
                try:
                    with open(announce, "r", encoding="utf-8") as fh:
                        info = json.load(fh)
                    break
                except (OSError, ValueError):
                    pass
            if proc.poll() is not None:
                break
            time.sleep(0.05)

        try:
            os.remove(announce)
        except OSError:
            pass

        if not info or not info.get("addr"):
            raise EngineError("engine failed to start (see %s)" % self.log_path)

        state = {"addr": info["addr"], "token": token, "pid": info.get("pid", proc.pid)}
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        os.replace(tmp, STATE_FILE)

        self._daemon_proc = proc
        self._attach(state["addr"], token)

    # -- plumbing ----------------------------------------------------------
    def _read_stream(self, stream):
        try:
            for line in stream:
                self._handle_message(line)
        except (OSError, ValueError):
            pass

    def _read_socket(self, sock):
        buf = b""
        try:
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    raw, buf = buf.split(b"\n", 1)
                    self._handle_message(raw)
        except (OSError, ValueError):
            pass

    def _handle_message(self, raw):
        if isinstance(raw, bytes):
            raw = raw.strip()
        else:
            raw = raw.strip().encode("utf-8", "ignore")
        if not raw:
            return
        try:
            msg = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            return
        rid = msg.get("id")
        if rid is None:
            return
        with self._lock:
            q = self._pending.pop(rid, None)
        if q is not None:
            q.put(msg)

    def _read_stderr(self, proc):
        try:
            with open(self.log_path, "a", encoding="utf-8") as fh:
                for line in proc.stderr:
                    fh.write(line)
                    fh.flush()
        except (OSError, ValueError):
            pass

    def request(self, action, timeout=30.0, **params):
        if self._writer is None and self._sock is None:
            raise EngineError("not connected to an engine")

        with self._lock:
            self._seq += 1
            rid = self._seq
            q = queue.Queue(maxsize=1)
            self._pending[rid] = q
            payload = {"id": rid, "action": action}
            if self._token:
                payload["token"] = self._token
            payload.update({k: v for k, v in params.items() if v is not None})
            try:
                line = json.dumps(payload) + "\n"
                if self._sock is not None:
                    self._sock.sendall(line.encode("utf-8"))
                else:
                    self._writer.write(line)
                    self._writer.flush()
            except (BrokenPipeError, OSError, ValueError) as exc:
                self._pending.pop(rid, None)
                raise EngineError("failed to talk to engine: %s" % exc)

        try:
            msg = q.get(timeout=timeout)
        except queue.Empty:
            with self._lock:
                self._pending.pop(rid, None)
            raise EngineError("engine timed out after %.0fs on %s" % (timeout, action))

        if not msg.get("ok"):
            raise EngineError(msg.get("error") or "engine returned an error")
        return msg

    # -- actions -----------------------------------------------------------
    def ping(self):
        return self.request("ping", timeout=10)

    def methods(self):
        return self.request("methods").get("methods", [])

    def start_task(self, method, target, port=0, threads=4, duration=0, rate=0, options=None):
        msg = self.request(
            "start",
            method=method,
            target=target,
            port=port,
            threads=threads,
            duration=duration,
            rate=rate,
            options=options or {},
        )
        return msg["task_id"]

    def stop_task(self, task_id):
        return self.request("stop", task_id=task_id)

    def status(self):
        return self.request("status").get("tasks", [])

    def shutdown(self):
        """Stop every task and terminate the engine daemon."""
        try:
            if self._writer is not None or self._sock is not None:
                self.request("shutdown", timeout=5)
        except EngineError:
            pass
        if self.ephemeral:
            proc = self.proc
            if proc is not None:
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
            self.proc = None
        else:
            self._close_transport()
            try:
                os.remove(STATE_FILE)
            except OSError:
                pass
