<p align="center">
  <img src="image/D-panel.png" alt="d-panel-logo" width="280">
</p>

<h1 align="center">D-panel</h1>

<p align="center">
  <a href="#installation"><img alt="version" src="https://img.shields.io/badge/version-1.0.0-00b4d8"></a>
  <a href="LICENSE"><img alt="license" src="https://img.shields.io/badge/license-GPL--3.0-blue"></a>
  <a href="https://www.archlinux.org"><img alt="platform" src="https://img.shields.io/badge/platform-%20Linux | MAC | WINDOWS-1793D1"></a>
  <a href="https://go.dev"><img alt="Go" src="https://img.shields.io/badge/Go-1.22%2B-00ADD8"></a>
  <a href="https://www.python.org"><img alt="Python" src="https://img.shields.io/badge/Python-3.14.10-00AB43"></a>
 
</p>


A stress-traffic / flood panel split into two parts, as requested:

- **Engine: Go** (`engine/`) — the `dengine` binary owns all attack methods,
  worker goroutines, rate limiting and counters. It speaks newline-delimited
  JSON over a loopback socket (or stdin/stdout).
- **CLI: Python** (`cli/`) — the `ddos_cli.py` front-end manages the engine
  process, gives you commands (start / status / watch / stop) and an
  interactive shell. The terminal UI is built with **rich**: gradient banner,
  spinners, animated live dashboard with throughput sparkline, styled tables.
  Without `rich` it falls back to plain text automatically.

```
ddos-panel/
├── engine/                     Go engine (module dengine, Go 1.22+)
│   ├── cmd/dengine/main.go     entry: stdio + daemon modes
│   └── internal/
│       ├── engine/             registry, task runner, task manager
│       ├── methods/            udp, tcp, http, slowloris, tls, syn, dns, amp, icmp
│       └── netutil/            checksum, DNS query builder, random helpers
├── cli/                        Python CLI
│   ├── ddos_cli.py             entry point: commands + interactive shell
│   ├── engine_client.py        daemon/child process client
│   └── display.py              rich UI toolkit (banner, tables, live dashboard)
├── requirements.txt            pip deps for the CLI (rich)
├── scripts/start.sh|start.bat  launch helpers
├── tests/smoke_test.py         loopback-only smoke test (127.0.0.1)
├── tests/fixtures/             self-signed cert/key used by the TLS test
├── docs/PROTOCOL.md            JSON line protocol reference
└── bin/linux-amd64/dengine     prebuilt Linux binary (built on demand elsewhere)
```

## Requirements

- **Python 3.8+**
- **rich ≥ 13** — optional but recommended: `pip install -r requirements.txt`
  (or just `pip install rich`). Without it the CLI runs in plain-text mode.
- **Go 1.22+** — only needed to build the engine; a prebuilt Linux x86-64
  binary ships in `bin/linux-amd64/`. On macOS/Windows the CLI builds the
  engine automatically on first run.
- `syn` and `icmp` need **Linux + root (or CAP_NET_RAW)**. Everything else
  (including `tls`) works as a normal user on Linux, macOS and Windows.

## Installation
 * termux
 ```
 pkg install python3 golang python-pip git
 ```
 * Debian and Debian base distro 
 ```
 sudo apt install python3 golang python-pip git
 ```
 * Arch and Arch base distro
 ```
 sudo pacman -S python3 go git python-pip
 ```

 * git clone 
 ```
 git clone https://github.com/BLACK-ZER-0/D-Panel.git ~/d-panel
 
 cd d-panel

 ```

## Quick start

```bash
pip install -r requirements.txt       # rich UI (optional, falls back without it)

# interactive shell (default)
python3 cli/ddos_cli.py
# or
./scripts/start.sh

# one-shot commands (they share the same background engine)
python3 cli/ddos_cli.py methods
python3 cli/ddos_cli.py start tls 127.0.0.1 -p 8443 -t 8 -d 30 -r 200
python3 cli/ddos_cli.py status
python3 cli/ddos_cli.py watch 1
python3 cli/ddos_cli.py stop t-1
python3 cli/ddos_cli.py stop all
python3 cli/ddos_cli.py shutdown
```

The CLI keeps a small local engine daemon running, so a task started by one
command stays alive and is visible to the next command. `shutdown` stops all
tasks and exits the daemon. Connection details live in `.dpanel/engine.json`
(loopback TCP + per-daemon token).

Rebuild the engine after changing Go code:

```bash
python3 cli/ddos_cli.py build
# or: cd engine && go build -o ../bin/linux-amd64/dengine ./cmd/dengine
```

## The rich UI

- **Banner + splash** — gradient ASCII logo and a short progress animation
  when the interactive shell starts.
- **Spinners** — shown while the engine daemon starts, a task is armed, or a
  build is running.
- **Task launched panel** — framed summary of the new task (target, threads,
  duration, rate, options).
- **`status`** — stat strip (tasks / running / sent / traffic / errors) plus
  a colour-styled table.
- **`watch [interval]`** — full-screen live dashboard: animated spinner in the
  state column, per-task throughput, total rate, a Unicode **sparkline** of
  throughput over time, peak rate, uptime, and a pulsing header spinner.
  Layout adapts to narrow terminals (drops columns below 100 columns).
- **Tables** — method list with descriptions and default ports, root badge,
  coloured states (`● running` / `✔ done` / `■ stopped`).

Environment switches:

| Variable | Effect |
| --- | --- |
| `DPANEL_NO_ANIM=1` | disable splash/spinner animations (static banner, no Live) |
| `NO_COLOR=1` | plain output |
| `--json` | machine-readable output only — no UI, no animation |

## Commands

| Command | What it does |
| --- | --- |
| `methods` | list methods with description, default port and root badge |
| `start <method> <target> [-p PORT] [-t THREADS] [-d SECONDS] [-r RATE] [--opt K=V ...]` | start a task |
| `status` | stat strip + table of all tasks (state, sent, bytes, errors, elapsed, rate) |
| `watch [interval]` | live animated dashboard until tasks finish or Ctrl+C |
| `stop <task_id \| all>` | stop one task or every active task |
| `shutdown` | stop all tasks and terminate the engine daemon |
| `build` | rebuild the Go engine binary |
| `version` | CLI + engine version panel |
| `shell` | interactive mode (default with no arguments) |

Global flags: `--engine PATH` (use a specific `dengine` binary),
`--json` (machine-readable output), `--version`.

Inside the interactive shell: `help`, `methods`, `clear`, `exit`.

### Methods

| Method | Default port | Options (`--opt KEY=VALUE`) | Notes |
| --- | --- | --- | --- |
| `udp` | 80 | `size=1024` | random payload datagrams |
| `tcp` | 80 | `size=1024`, `timeout_ms=2000` | connect, send payload, close |
| `http` | 80 | `paths=/a,/b`, `timeout_ms=3000` | GET with random UA / X-Forwarded-For |
| `slowloris` | 80 | `hold=15`, `timeout_ms=5000` | one held half-open connection per worker |
| `tls` | 443 | `sni=`, `random_sni=false`, `random_ciphers=true`, `min_version=1.2`, `alpn=h2,http/1.1`, `timeout_ms=3000` | full TLS handshake per connection; randomized SNI / cipher subset / ALPN |
| `dns` | 53 | `domain=example.com`, `qtype=1`, `random_subdomain=true` | UDP DNS queries |
| `amp` | 53 / 123 / 161 | `mode=dns\|ntp\|snmp`, `domain=example.com` | reflection probes; port defaults by mode |
| `syn` | 80 | `source_ip=0.0.0.0` | raw TCP SYN, Linux + root |
| `icmp` | – | `size=1024` | raw ICMP echo, Linux + root |

`rate` is the total across all threads (0 = unlimited). `duration 0` runs
until you `stop` it.

### TLS method details

`tls` performs a full TLS handshake against `target:port` (default 443) on
every strike:

1. TCP connect with `timeout_ms` deadline
2. TLS ClientHello with
   - `ServerName` = `sni` (or the target), optionally prefixed with a random
     label when `random_sni=true` (e.g. `k3f9x2ab.example.com`)
   - a random subset of TLS 1.2 cipher suites when `random_ciphers=true`
   - `ALPN` list from `alpn` (`none` disables ALPN)
   - `MinVersion` from `min_version` (`1.0` … `1.3`)
3. handshake completes (or fails on the server side), connection closes
4. bytes exchanged are counted in the `bytes` column

Certificates are not verified (`InsecureSkipVerify`), so it works against
self-signed endpoints too.

### Examples

```bash
# TLS handshake flood, 8 workers, 30s, 200 handshakes/sec total
python3 cli/ddos_cli.py start tls example.com -t 8 -d 30 -r 200

# TLS with randomized SNI labels (each handshake uses a fresh subdomain)
python3 cli/ddos_cli.py start tls 127.0.0.1 -p 8443 -t 16 -d 30 --opt sni=example.com --opt random_sni=true

# TLS with custom SNI + TLS 1.3 only + no ALPN
python3 cli/ddos_cli.py start tls 127.0.0.1 -p 8443 --opt sni=localhost --opt min_version=1.3 --opt alpn=none

# 200 HTTP requests/sec for 30s against a local test server
python3 cli/ddos_cli.py start http 127.0.0.1 -p 8080 -t 8 -d 30 -r 200

# UDP flood with 1400-byte datagrams, unlimited rate, until stopped
python3 cli/ddos_cli.py start udp 127.0.0.1 -p 9000 --opt size=1400
python3 cli/ddos_cli.py watch 1
python3 cli/ddos_cli.py stop t-1

# Slowloris: 100 half-open connections held for 60s each
python3 cli/ddos_cli.py start slowloris 127.0.0.1 -p 8080 -t 100 -d 60 --opt hold=60

# DNS query flood / NTP monlist reflection probe
python3 cli/ddos_cli.py start dns 127.0.0.1 -p 53 --opt domain=example.com
python3 cli/ddos_cli.py start amp 127.0.0.1 --opt mode=ntp

# Raw SYN flood (Linux, run as root)
sudo python3 cli/ddos_cli.py start syn 127.0.0.1 -p 8080 -d 10
```

### JSON output

```bash
python3 cli/ddos_cli.py --json start udp 127.0.0.1 -p 9000 -d 5
# {"ok": true, "task_id": "t-1"}
python3 cli/ddos_cli.py --json status
python3 cli/ddos_cli.py --json watch 1   # NDJSON: one snapshot object per line
```

## Engine architecture notes

- One goroutine per worker (`-t`), each calling `Strike` in a loop.
- Rate limiting is a per-worker ticker: interval = `threads / rate` seconds.
- Errors are counted and the worker backs off 20 ms to avoid spinning.
- `duration` runs a timer that calls `Stop("done")`; `stop` calls
  `Stop("stopped")`. Both close the stop channel and close sockets/conns.
- UDP/DNS/AMP use one unconnected UDP socket per worker and `WriteTo`, so
  ICMP port-unreachable replies are not miscounted as send errors.
- `tls` dials TCP, wraps the conn in a byte-counting adapter, runs
  `tls.Client(...).Handshake()` with a per-strike randomized config, then
  closes. TLS 1.3 cipher suites are negotiated by Go; `random_ciphers`
  applies to the TLS 1.2 suite list in the ClientHello.
- `syn` builds a 40-byte IP+TCP SYN packet with a random spoofed source IP
  (or `source_ip`) and a valid TCP checksum; `icmp` builds echo requests with
  checksum. Both use raw sockets and are Linux-only.
- The manager keeps up to 200 task snapshots for `status`.

Protocol details: see [`docs/PROTOCOL.md`](docs/PROTOCOL.md).

## Tests

```bash
python3 tests/smoke_test.py
```

Starts local HTTP/TCP/UDP/TLS sinks on 127.0.0.1 (the TLS sink uses the
self-signed fixture cert in `tests/fixtures/`) and drives each method through
the real engine + CLI client, checks counters increase and tasks stop
correctly, and verifies `syn`/`icmp` either run (as root) or fail with a clean
permission error. Loopback only.


---

# 📸 Screenshots

<p align="center">
   <img src="image/inter-face.png" alt="inter face" width="45%" />
  &nbsp;&nbsp;
  <img src="image/inter-face-2.png" alt="inter face 2" width="45%" />
  &nbsp;&nbsp;
  <img src="image/help-menu.png" alt="help menu" width="45%" />
  &nbsp;&nbsp; <img src="image/methods-menu.png" alt="methods menu" width="45%" />
  &nbsp;&nbsp;
  <img src="image/attack-test.png" alt="attack test" width="45%" />
  &nbsp;&nbsp;
  <img src="image/attack-test-1.png" alt="attack test 1" width="45%" />
  &nbsp;&nbsp;
  <img src="image/attack-test-2.png" alt="attack test 2" width="45%" />
  &nbsp;&nbsp;
  <img src="image/result.png" alt="result" width="45%" />
  &nbsp;&nbsp;
  </p>

* note : check [docs/](docs) for result 

---



# ⚠️ Legal & Ethical Notice
 
**strictly for educational and authorized security testing.**
* Do not test systems without explicit permission.
* Misuse may be illegal.
* The author takes no responsibility for improper use.

Always test responsibly and ethically.
 
## ⚠ Disclaimer

**D-Panel** sends benign probing requests to the target you specify. Use it only
on systems you are authorised to test. The authors are not responsible for
misuse.

---

# 👤 Autor Info

* Developer — **BLACK ZERO**
* 🌐 GitHub: [BLACK-ZER-0](https://github.com/BLACK-ZER-0)
* 🛡️ OWNER - *BLACK ZERO*

---

# ⭐ Support & Contribution

## If you find this project useful
  * Star the repository
  * Share it with learners
  * Contribute improvements or bug fixes
---
