#!/usr/bin/env bash
# Foreground supervisor for one private NATS and HTTP instance.
set -euo pipefail
base=$(cd -P "$(dirname "$0")" && pwd)
cd "$base"
umask 077
host="${AC_BIND:-127.0.0.1}"
if [[ -f "$base/../venv/.agent-comm-runtime" ]]; then
  py="${PYTHON:-$base/../venv/bin/python}"
  mkdir -p "$base/../relay"
  cd "$base/../relay"
elif [[ -x "$base/.venv/bin/python" ]]; then
  py="${PYTHON:-$base/.venv/bin/python}"
else
  py="${PYTHON:-$HOME/.agent-comm/venv/bin/python}"
fi
server="${NATS_BIN:-}"
if [[ -z "$server" ]]; then
  server=$("$py" "$base/tools/nats_tools.py" --path nats-server)
fi
"$py" -c 'import nats'
"$server" -t -c "$base/nats.conf"
broker=''
http=''
web=''
cleanup() {
  if [[ -n "$web" ]]; then kill "$web" 2>/dev/null || true; fi
  if [[ -n "$http" ]]; then kill "$http" 2>/dev/null || true; fi
  if [[ -n "$broker" ]]; then kill "$broker" 2>/dev/null || true; fi
  wait || true
}
trap cleanup EXIT
trap 'exit 130' INT TERM
"$server" -c "$base/nats.conf" -a "$host" &
broker=$!
"$py" "$base/fileserver.py" --bind "$host" --root files &
http=$!
sleep 1
kill -0 "$broker" "$http"
AC_NATS="nats://$host:4222" "$py" "$base/comm.py" init
if [[ "${AC_WEB:-1}" != 0 ]]; then
  AC_NATS="nats://$host:4222" AC_FILES="http://$host:8787" "$py" "$base/webserver.py" &
  web=$!
fi
echo "Agent Comm v3.1 ready on $host (4222, 8787)"
while kill -0 "$broker" 2>/dev/null && kill -0 "$http" 2>/dev/null; do
  if [[ -n "$web" ]] && ! kill -0 "$web" 2>/dev/null; then
    echo "Web console stopped. Check AC_WEB_PORT and webserver.py logs. Messaging services remain available." >&2
    web=""
  fi
  sleep 2
done
exit 1
