#!/usr/bin/env bash
# Build with a memory limit so an out-of-memory kill hits the build and not the
# runner agent; the job then survives to report what happened.
# usage: build_in_cgroup.sh <csv> <command...>
set -uo pipefail
here=$(cd "$(dirname "$0")" && pwd)
csv=$1; shift
cgfile=$(mktemp)

avail=$(awk '/MemAvailable/{print $2 * 1024}' /proc/meminfo)
limit=${MEM_LIMIT_BYTES:-$((avail - 512 * 1024 * 1024))}
echo "MemAvailable before the build: $((avail >> 20)) MiB, build limit: $((limit >> 20)) MiB, nproc: $(nproc)"
swapon --show; free -m

python3 "$here/memwatch.py" run "$cgfile" "$csv" &
watcher=$!

# systemd 253+ stops the whole scope (SIGTERM) after one OOM kill; keep it running
# so that the counters can still be read. Older versions already behave this way.
props=(-p "MemoryMax=$limit")
[ -n "${SWAP_LIMIT_BYTES:-}" ] && props+=(-p "MemorySwapMax=$SWAP_LIMIT_BYTES")
if [ "$(systemctl --version | awk 'NR==1{print int($2)}')" -ge 253 ]; then
  props+=(-p OOMPolicy="${OOM_POLICY:-continue}")
fi

inner='echo "/sys/fs/cgroup$(cut -d: -f3- /proc/self/cgroup)" > "$0"; "$@"; rc=$?; sleep 2; exit $rc'
if [ "${USER_SCOPE:-0}" = 1 ]; then
  systemd-run --user --scope --quiet "${props[@]}" \
    bash -c "$inner" "$cgfile" "$@"
else
  sudo -E env "PATH=$PATH" "HOME=$HOME" \
    systemd-run --scope --quiet --uid="$(id -u)" --gid="$(id -g)" "${props[@]}" \
    bash -c "$inner" "$cgfile" "$@"
fi
rc=$?

sleep 1
kill "$watcher"; wait "$watcher" 2>/dev/null
echo "build exit code: $rc"
exit "$rc"
