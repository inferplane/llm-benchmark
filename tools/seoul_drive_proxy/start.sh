#!/bin/bash
# Start the Kimi proxy for bench.seoul_drive_agent on 127.0.0.1:4011.
# usage: tools/seoul_drive_proxy/start.sh <state-dir>
# <state-dir> holds master.key (created here, mode 600, never committed), proxy.pid,
# proxy.log and calls.jsonl (per-call usage, see usage_log.py).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
state="${1:?state dir}"
mkdir -p "$state"
[ -f "$state/master.key" ] || (umask 077; python3 -c 'import secrets;print("sk-"+secrets.token_hex(24))' > "$state/master.key")
if [ -f "$state/proxy.pid" ] && kill -0 "$(cat "$state/proxy.pid")" 2>/dev/null; then kill "$(cat "$state/proxy.pid")"; sleep 3; fi
cd "$here"
LITELLM_MASTER_KEY="$(cat "$state/master.key")" SEOUL_PROXY_CALL_LOG="$state/calls.jsonl" \
  setsid uvx --python 3.12 --from "litellm[proxy]==1.113.4" python run_proxy.py \
  --config config.yaml --host 127.0.0.1 --port 4011 > "$state/proxy.log" 2>&1 &
echo $! > "$state/proxy.pid"
for _ in $(seq 120); do
  curl -sf -m 2 http://127.0.0.1:4011/health/liveliness > /dev/null && exit 0
  sleep 2
done
echo "proxy did not come up; see $state/proxy.log" >&2; exit 1
