# DPanel engine protocol

`dengine` (Go) is the attack engine. `ddos_cli.py` (Python) is the CLI and
speaks to it with **newline-delimited JSON**: one JSON object per line in,
one JSON object per line out.

## Modes

| Mode | How to start | Used by |
| --- | --- | --- |
| stdio | `dengine` | child process (tests / `--ephemeral`) |
| daemon | `dengine -listen 127.0.0.1:0 -token T -announce FILE` | the Python CLI (default) |

In daemon mode the engine listens on a **loopback** TCP address only. Every
request must carry the shared `token` passed on the command line, otherwise
the engine answers `{"ok": false, "error": "unauthorized"}`.

When `-announce FILE` is given, the engine writes
`{"addr": "127.0.0.1:<port>", "pid": <pid>, "version": "1.1.0"}` to FILE once
the listener is ready. The Python CLI uses this to discover the port.

## Request

```json
{"id": 1, "action": "start", "method": "udp", "target": "127.0.0.1",
 "port": 9000, "threads": 4, "duration": 30, "rate": 0,
 "options": {"size": 1024}}
```

| Field | Meaning |
| --- | --- |
| `id` | echoed back unchanged; used to match responses |
| `token` | required in daemon mode |
| `action` | `ping`, `version`, `methods`, `start`, `stop`, `status`, `shutdown` |
| `method` | attack method name (see `methods`) |
| `target` | host or IP |
| `port` | target port; `0`/omitted = method default |
| `threads` | worker goroutines (default 4, max 1024) |
| `duration` | seconds before auto-stop; `0` = run until stopped |
| `rate` | total packets/requests per second across all threads; `0` = unlimited |
| `options` | method-specific options (see below) |
| `task_id` | for `stop`: task ID or `"all"` |

## Responses

Every response has `ok` and the echoed `id`.

```json
{"id": 1, "ok": true, "task_id": "t-1"}
{"id": 2, "ok": true, "methods": [{"name": "udp", "needs_root": false}, ...]}
{"id": 3, "ok": true, "stopped": 1}
{"id": 4, "ok": true, "tasks": [ ... ]}
{"id": 5, "ok": true, "pong": true, "version": "1.1.0"}
{"id": 6, "ok": true, "bye": true}
{"id": 7, "ok": false, "error": "unknown method \"xyz\""}
```

`shutdown` stops all tasks and makes the engine exit.

### Task snapshot (`status`)

```json
{
  "id": "t-1",
  "method": "http",
  "target": "127.0.0.1",
  "port": 8080,
  "threads": 4,
  "duration": 30,
  "rate": 100,
  "state": "running",
  "sent": 1234,
  "bytes": 567890,
  "errors": 2,
  "started_at": "2026-12-26T14:00:00+08:00",
  "elapsed_sec": 12.3
}
```

`state` is `running`, `stopped` (user `stop`) or `done` (duration reached).

## Methods

| Method | Default port | Option keys | Notes |
| --- | --- | --- | --- |
| `udp` | 80 | `size` (default 1024, max 65000) | random payload datagrams |
| `tcp` | 80 | `size`, `timeout_ms` (default 2000) | connect, send payload, close |
| `http` | 80 | `paths` (comma separated), `timeout_ms` (default 3000) | GET with random UA / X-Forwarded-For |
| `tls` | 443 | `sni`, `random_sni` (default false), `random_ciphers` (default true), `min_version` (`1.0`\|`1.1`\|`1.2`\|`1.3`, default `1.2`), `alpn` (default `h2,http/1.1`), `timeout_ms` (default 3000) | TCP connect + full TLS handshake, random SNI / cipher subset / ALPN per attempt |
| `slowloris` | 80 | `hold` (seconds, default 15), `timeout_ms` (default 5000) | one held half-open connection per worker |
| `dns` | 53 | `domain`, `qtype` (default 1), `random_subdomain` (default true) | UDP queries |
| `amp` | 53 / 123 / 161 | `mode` = `dns` \| `ntp` \| `snmp`, `domain` | reflection probes; port defaults by mode |
| `syn` | 80 | `source_ip` | raw TCP SYN; Linux + root/CAP_NET_RAW |
| `icmp` | – | `size` (default 1024) | raw ICMP echo; Linux + root/CAP_NET_RAW |

`needs_root: true` means the method needs root or `CAP_NET_RAW`; without it
`start` returns an `ok: false` error (`raw socket failed ...`).

## Daemon state file

The Python CLI keeps the daemon connection info in `.dpanel/engine.json`:

```json
{"addr": "127.0.0.1:44665", "token": "...", "pid": 1675}
```

If the file points at a dead engine, the CLI discards it and starts a new one.
`ddos_cli.py shutdown` stops every task and removes the file.
