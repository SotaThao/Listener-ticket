#!/bin/bash
# Everything the Microbig Agent starts runs in here: its CLI, its shell, the browser, npm and the checks. Nexora's GĐ2
# runs the Agent of another vendor in here too, when Codex fails.
# It sees its own work folder, the read-only source, the tools and the network. It sees no token, no Listener
# data and no other ticket. Codex is called with its own arguments; `--run DIR cmd...` runs one command instead;
# `--vendor NAME [--put FILE TEXT | --pass FILE PATH | --see PATH]... -- cmd...` runs the CLI of another vendor, see
# vendor-agent.mjs: FILE is made in its home from a text or a copy, and PATH of --see is there to read;
# `--vendor NAME --login -- cmd...` lets that CLI sign in and keep its login, see add-vendor.sh.
set -euo pipefail

data=$(realpath -e -- "${MICROBIG_DATA:-/data/agentfleet/microbig}")
work=$(realpath -e -- "$GD2_TICKET_DIR")
tickets=${GD2_TICKETS_ROOT:+$(realpath -m -- "$GD2_TICKETS_ROOT")}
allowed() { [[ $1 == "$data"/work/?* || ( -n $tickets && $1 == "$tickets"/?*/ticket-?* ) ]]; }
allowed "$work" || { echo "sandbox: folder not allowed" >&2; exit 64; }

node=${GD2_NODE:-/opt/agentfleet/gd2/node}
codex=${MICROBIG_CODEX:-/opt/codex-exec-0.180.0}
tools=${MICROBIG_TOOLS:-/opt/microbig-tools}
login=${CODEX_LOGIN:-/run/tg-gd2-codex/auth.json}
home=/home/agent

args=(--die-with-parent --new-session --unshare-user --unshare-pid --unshare-ipc --unshare-uts --cap-drop ALL
  --clearenv --hostname microbig
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 --symlink usr/sbin /sbin
  --proc /proc --dev /dev --tmpfs /tmp --tmpfs "$home" --dir /run
  --ro-bind "$node" "$node" --ro-bind /opt/agentfleet/gd2/node_modules /opt/agentfleet/gd2/node_modules
  --ro-bind /opt/agentfleet/gd2/browsers /opt/agentfleet/gd2/browsers --ro-bind "$tools" "$tools"
  --bind "$work" "$work"
  --setenv HOME "$home" --setenv LANG C.UTF-8 --setenv PATH "$tools/bin:/usr/bin:/bin"
  --setenv PLAYWRIGHT_BROWSERS_PATH /opt/agentfleet/gd2/browsers --setenv GD2_TICKET_DIR "$work"
  --setenv NEXT_TELEMETRY_DISABLED 1 --setenv WRANGLER_SEND_METRICS false --setenv CONTENT_SOURCE git)
for path in /etc/ssl /etc/ca-certificates /etc/hosts /etc/nsswitch.conf /etc/passwd /etc/group /etc/fonts \
            /etc/ld.so.cache /etc/alternatives /etc/localtime; do
  args+=(--ro-bind-try "$path" "$path")
done
# On Ubuntu this is a link into /run, which is hidden here.
args+=(--ro-bind "$(realpath -e /etc/resolv.conf)" /etc/resolv.conf)
[[ -d $data/source/current ]] && args+=(--ro-bind "$(realpath -e "$data/source/current")" /microbig)

if [[ ${1:-} == --run ]]; then
  dir=$(realpath -e -- "$2"); shift 2
  allowed "$dir" || { echo "sandbox: folder not allowed" >&2; exit 64; }
  exec /usr/bin/bwrap "${args[@]}" --bind "$dir" "$dir" --chdir "$dir" -- "$@"
fi
# A vendor gets its own program and login, never Codex's. The files are private copies, so what a CLI writes is dropped.
if [[ ${1:-} == --vendor ]]; then
  [[ $2 =~ ^[a-z][a-z0-9-]{0,30}$ ]] || { echo "sandbox: vendor not allowed" >&2; exit 64; }
  vendor=${MICROBIG_VENDORS:-/data/agent-vendors}/$2; shift 2
  args+=(--ro-bind "$vendor/program" "$vendor/program")
  if [[ $1 == --login ]]; then
    exec /usr/bin/bwrap "${args[@]}" --bind "$vendor/login/home" "$home" --chdir "$work" -- "${@:3}"
  fi
  while [[ $1 != -- ]]; do
    case $1 in
    --put) exec {fd}< <(printf %s "$3"); args+=(--perms 0600 --file "$fd" "$home/$2"); shift 3 ;;
    --pass) exec {fd}< "$3"; args+=(--perms 0600 --file "$fd" "$home/$2"); shift 3 ;;
    --see) args+=(--ro-bind-try "$2" "$2"); shift 2 ;;
    *) echo "sandbox: option not allowed" >&2; exit 64 ;;
    esac
  done
  while IFS= read -r -d '' file; do
    exec {fd}< "$vendor/login/home/$file"; args+=(--perms 0600 --file "$fd" "$home/$file")
  done < <(find "$vendor/login/home" -type f -printf '%P\0' 2>/dev/null)
  # Keys go through a pipe: every user of this machine can read the arguments of a process.
  if [[ -f $vendor/login/env ]]; then
    exec {fd}< <(while IFS= read -r line; do [[ $line != *=* ]] || printf '%s\0' --setenv "${line%%=*}" "${line#*=}"; done < "$vendor/login/env")
    args+=(--args "$fd")
  fi
  shift
  exec /usr/bin/bwrap "${args[@]}" --chdir "$work" -- "$@"
fi
# Only this branch gets the login of Codex, which has no refresh token.
exec /usr/bin/bwrap "${args[@]}" --ro-bind "$codex" "$codex" --dir "$home/.codex" \
  --ro-bind "$(realpath -e "$login")" "$home/.codex/auth.json" --setenv CODEX_HOME "$home/.codex" \
  --chdir "$work" -- "$codex/node_modules/@openai/codex/bin/codex.js" "$@"
