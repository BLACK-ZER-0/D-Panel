#!/usr/bin/env python3
"""Loopback smoke test for the DPanel engine + CLI client.

Starts local HTTP/TCP/UDP sinks on 127.0.0.1 and drives them through the Go
engine via the Python client. Only talks to 127.0.0.1 — safe to run anywhere.
"""

import os
import socket
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "cli"))

from engine_client import EngineClient, EngineError  # noqa: E402


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class QuietHTTPServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        # Clients disconnect early during flood tests; keep the output clean.
        pass


def udp_echo(sock, stop):
    sock.settimeout(0.2)
    while not stop.is_set():
        try:
            data, addr = sock.recvfrom(65535)
            sock.sendto(data, addr)
        except socket.timeout:
            continue
        except OSError:
            break


def tls_sink(sock, ctx, stop):
    sock.settimeout(0.2)
    while not stop.is_set():
        try:
            conn, _ = sock.accept()
        except socket.timeout:
            continue
        except OSError:
            break
        try:
            conn.settimeout(2)
            tconn = ctx.wrap_socket(conn, server_side=True)
            try:
                tconn.recv(1024)
            finally:
                tconn.close()
        except (ssl.SSLError, OSError):
            try:
                conn.close()
            except OSError:
                pass


# Self-signed test certificate (CN=localhost, expires 2036). Test fixture only.
CERT_FILE = os.path.join(ROOT, "tests", "fixtures", "cert.pem")
KEY_FILE = os.path.join(ROOT, "tests", "fixtures", "key.pem")


def make_tls_listener():
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(CERT_FILE, KEY_FILE)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    return sock, ctx, sock.getsockname()[1]


def tcp_sink(sock, stop):
    sock.settimeout(0.2)
    while not stop.is_set():
        try:
            conn, _ = sock.accept()
        except socket.timeout:
            continue
        except OSError:
            break
        try:
            conn.recv(65535)
        except OSError:
            pass
        finally:
            conn.close()


def main():
    stop = threading.Event()

    httpd = QuietHTTPServer(("127.0.0.1", 0), Handler)
    http_port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp.bind(("127.0.0.1", 0))
    udp_port = udp.getsockname()[1]
    threading.Thread(target=udp_echo, args=(udp, stop), daemon=True).start()

    tcp = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    tcp.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    tcp.bind(("127.0.0.1", 0))
    tcp.listen(128)
    tcp_port = tcp.getsockname()[1]
    threading.Thread(target=tcp_sink, args=(tcp, stop), daemon=True).start()

    tls_sock = None
    tls_port = 0
    if os.path.isfile(CERT_FILE) and os.path.isfile(KEY_FILE):
        tls_sock, tls_ctx, tls_port = make_tls_listener()
        threading.Thread(target=tls_sink, args=(tls_sock, tls_ctx, stop), daemon=True).start()

    client = EngineClient()
    client.start()
    failures = []

    methods = sorted(m["name"] for m in client.methods())
    expected = ["amp", "dns", "http", "icmp", "slowloris", "syn", "tcp", "tls", "udp"]
    ok = methods == expected
    print("%s %-10s %s" % ("PASS" if ok else "FAIL", "methods", ", ".join(methods)))
    if not ok:
        failures.append("methods")

    def run_case(name, method, port, opts=None, threads=2, duration=2, rate=100):
        try:
            tid = client.start_task(
                method, "127.0.0.1", port=port, threads=threads,
                duration=duration, rate=rate, options=opts or {},
            )
        except EngineError as exc:
            print("FAIL %-10s start error: %s" % (name, exc))
            failures.append(name)
            return
        time.sleep(duration + 0.7)
        snap = next((t for t in client.status() if t["id"] == tid), None)
        if not snap:
            print("FAIL %-10s no snapshot" % name)
            failures.append(name)
            return
        ok = snap["sent"] > 0 and snap["state"] in ("done", "stopped")
        print("%s %-10s sent=%-6d bytes=%-9d errors=%-6d state=%s" % (
            "PASS" if ok else "FAIL", name, snap["sent"], snap["bytes"], snap["errors"], snap["state"]))
        if not ok:
            failures.append(name)

    run_case("udp", "udp", udp_port)
    run_case("tcp", "tcp", tcp_port)
    run_case("http", "http", http_port)
    run_case("dns", "dns", udp_port, opts={"domain": "example.com"})
    run_case("amp", "amp", udp_port, opts={"mode": "dns", "domain": "example.com"})
    run_case("amp-ntp", "amp", udp_port, opts={"mode": "ntp"})
    run_case("amp-snmp", "amp", udp_port, opts={"mode": "snmp"})
    run_case("slowloris", "slowloris", http_port, opts={"hold": 2}, threads=2, duration=2, rate=0)
    if tls_sock is not None:
        run_case("tls", "tls", tls_port, opts={"sni": "localhost", "timeout_ms": 2000})
    else:
        print("SKIP tls        fixtures missing (%s)" % CERT_FILE)

    # Manual stop before the duration expires.
    tid = client.start_task("udp", "127.0.0.1", port=udp_port, threads=2, duration=0, rate=50)
    time.sleep(0.6)
    client.stop_task(tid)
    snap = next(t for t in client.status() if t["id"] == tid)
    ok = snap["state"] == "stopped" and snap["sent"] > 0
    print("%s %-10s sent=%d state=%s" % ("PASS" if ok else "FAIL", "stop", snap["sent"], snap["state"]))
    if not ok:
        failures.append("stop")

    # stop all
    client.start_task("udp", "127.0.0.1", port=udp_port, threads=1, duration=0, rate=20)
    client.start_task("udp", "127.0.0.1", port=udp_port, threads=1, duration=0, rate=20)
    time.sleep(0.3)
    res = client.stop_task("all")
    active = [t for t in client.status() if t["state"] == "running"]
    ok = res.get("stopped") == 2 and not active
    print("%s %-10s stopped=%s active=%d" % ("PASS" if ok else "FAIL", "stop-all", res.get("stopped"), len(active)))
    if not ok:
        failures.append("stop-all")

    # Raw-socket methods: run them when root, otherwise expect a clean refusal.
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        run_case("syn", "syn", tcp_port)
        run_case("icmp", "icmp", 0)
    else:
        for method, port in (("syn", 80), ("icmp", 0)):
            try:
                client.start_task(method, "127.0.0.1", port=port, threads=1, duration=1)
                print("FAIL %-10s expected permission error but task started" % method)
                failures.append(method)
            except EngineError as exc:
                print("PASS %-10s refused without root: %s" % (method, exc))

    stop.set()
    httpd.shutdown()
    udp.close()
    tcp.close()
    if tls_sock is not None:
        tls_sock.close()
    client.shutdown()

    print("\n%s" % ("ALL PASSED" if not failures else "FAILED: " + ", ".join(failures)))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
