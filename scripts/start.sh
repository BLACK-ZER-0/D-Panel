#!/usr/bin/env bash
# Start the DPanel CLI (interactive shell by default).
# Any arguments are passed straight to cli/ddos_cli.py.
#
#   ./scripts/start.sh                    # interactive shell
#   ./scripts/start.sh methods            # one-shot command
#   REBUILD=1 ./scripts/start.sh          # force-rebuild the Go engine first
set -euo pipefail
cd "$(dirname "$0")/.."

if [ "${REBUILD:-0}" = "1" ]; then
  python3 cli/ddos_cli.py build
fi

exec python3 cli/ddos_cli.py "$@"
