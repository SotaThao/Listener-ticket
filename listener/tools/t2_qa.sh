#!/usr/bin/env bash
# T2 QA only. stdin is a single JSON request, stdout is its readback.
set -euo pipefail
umask 077
ulimit -c 0
export PATH="$HOME/.local/bin:/usr/bin:/bin"
[[ $# -eq 1 && $(hostname -s) == gw-01 && $(id -un) == startechai ]] || exit 75
W=$(realpath -e -- "$1")
src=$(realpath -e -- "$(dirname -- "$0")/t2_qa.mjs")
cd "$W"
for d in . private-t2 private-t2/{qa,writer,gate}; do
  [[ -d "$d" && ! -L "$d" && -O "$d" && $(stat -c %a "$d") = 700 ]] || exit 76
done
exec 9>private-t2/.qa.lock 7>private-t2/.writer.lock
flock -n 9 && flock -n 7 || exit 73
[[ ! -e private-t2/gate/approval.json && ! -L private-t2/gate/approval.json ]] || exit 77
for f in private-t2/writer/session.json private-t2/gate/target.json; do
  [[ -f "$f" && ! -L "$f" && -O "$f" && $(stat -c %a:%h "$f") == 600:1 ]] || exit 77
done
pipe=$(mktemp -d /tmp/t2-qa.XXXXXXXXXX)
env -i PATH=/usr/bin:/bin /usr/bin/python3 -IB "$W/run/github-t2/egress.py" "$pipe/out" \
  </dev/null 9>&- 7>&- &
proxy_pid=$!
finish_qa(){
  kill "$proxy_pid" 2>/dev/null || :
  wait "$proxy_pid" 2>/dev/null || :
  [[ ! -S "$pipe/out" ]] || unlink "$pipe/out"
  rmdir -- "$pipe" || :
}
trap finish_qa EXIT
trap 'exit 130' INT TERM HUP
for i in {1..100}; do
  [[ ! -S "$pipe/out" ]] || break
  kill -0 "$proxy_pid"
  sleep .05
done
test -S "$pipe/out"
box=(bwrap --unshare-net --unshare-pid --unshare-ipc --die-with-parent --new-session --clearenv
  --setenv HOME /tmp/home --setenv LANG C.UTF-8 --setenv PATH /usr/bin:/bin
  --setenv PLAYWRIGHT_BROWSERS_PATH /browsers
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 --symlink usr/sbin /sbin
  --proc /proc --dev /dev --tmpfs /dev/shm --tmpfs /tmp --perms 0700 --dir /tmp/home
  --ro-bind "$(readlink -f "$(command -v node)")" /node --ro-bind "$src" /read.mjs
  --ro-bind "$W/runtime/node_modules" /node_modules --ro-bind "$W/runtime/browsers" /browsers
  --perms 0700 --dir /auth --ro-bind "$W/private-t2/writer/session.json" /auth/session.json
  --dir /gate --ro-bind "$W/private-t2/gate/target.json" /gate/target.json
  --ro-bind "$pipe" /pipe --chdir /tmp/home)
for p in /etc/fonts /etc/ld.so.cache /etc/ssl/certs /etc/hosts /etc/resolv.conf /etc/nsswitch.conf; do
  box+=(--ro-bind "$p" "$p")
done
timeout --kill-after=10s 155s "${box[@]}" /bin/bash -ceu '
  socat TCP4-LISTEN:17893,bind=127.0.0.1,reuseaddr,fork UNIX-CONNECT:/pipe/out </dev/null 2>/dev/null &
  pid=$!
  trap "kill $pid 2>/dev/null || :" EXIT
  sleep .1
  kill -0 "$pid"
  /node --no-warnings /read.mjs
' 9>&- 7>&-
