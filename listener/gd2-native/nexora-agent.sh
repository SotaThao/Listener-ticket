#!/bin/bash
# The parent sets only a phase and a private directory. Never pass its environment to project code.
set -euo pipefail
umask 077
root=/data/agentfleet/nexora/work
tools=/opt/nexora-tools
cache=/data/agentfleet/nexora/cache
home=/home/agent
# .NET looks up the home of the user by its number, not by HOME.
exec {user}< <(echo "agent:x:$(id -u):$(id -g)::$home:/usr/sbin/nologin")
valid() { [[ $1 =~ ^$root/[1-9][0-9]{0,9}-(fix|live|check)-[a-f0-9]{16}/$2$ && $(realpath -e -- "$1") == "$1" ]]; }
args=(--unshare-all --die-with-parent --new-session --cap-drop ALL --clearenv
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64
  --dev /dev --proc /proc --tmpfs /tmp --tmpfs "$home" --dir /run
  --ro-bind "$tools" "$tools" --ro-bind-data "$user" /etc/passwd --setenv LANG C.UTF-8 --setenv HOME "$home"
  --setenv PATH "$tools/bin:/usr/bin:/bin")
for p in /etc/ssl /etc/hosts /etc/group /etc/ld.so.cache /etc/alternatives /etc/fonts; do
  args+=(--ro-bind-try "$p" "$p")
done

# Programs without proxy support of their own reach the relay of the parent through this port.
relay=(/bin/bash -ec '
  socat TCP-LISTEN:8181,bind=127.0.0.1,reuseaddr,fork UNIX-CONNECT:/run/model &
  exec "$@"' --)
proxy=(--setenv HTTPS_PROXY http://127.0.0.1:8181 --setenv https_proxy http://127.0.0.1:8181 --setenv NODE_USE_ENV_PROXY 1)

if [[ $1 == --fetch || $1 == --build || $1 == --serve ]]; then
  phase=$1; dir=$2; shift 2
  valid "$dir" 'repo/(be|fe)' || exit 64
  job=${dir%/repo/*}
  args+=(--chdir "$dir" --setenv CI true --setenv DOTNET_ROOT "$tools/dotnet"
    --setenv DOTNET_CLI_TELEMETRY_OPTOUT 1 --setenv DOTNET_NOLOGO 1
    --setenv SKIP_DB_INITIALIZATION true --setenv ASPNETCORE_ENVIRONMENT Test
    --setenv DOTNET_ENVIRONMENT Test --setenv NuGetAudit false)
  if [[ $phase == --serve ]]; then
    # Only a synthetic overlay provisioned by operations can start a local API.
    key=${job##*/}
    fixture=/etc/tg-delivery-nexora/fixtures/${key%%-*}.json
    [[ $dir == */be && -f $fixture && ! -L $fixture && $(stat -c %u "$fixture") == 0 ]] || exit 65
    exec /usr/bin/bwrap "${args[@]}" --ro-bind "$dir" "$dir" --bind "$job/api" /run/api \
      --ro-bind "$fixture" /run/fixture.json --setenv APP_CONFIG_OVERLAY_PATH /run/fixture.json \
      --setenv DOTNET_STARTUP_HOOKS "$tools/hook/NexoraLocal.dll" --setenv ASPNETCORE_URLS http://127.0.0.1:5088 \
      --chdir "$dir/backend/src/Web" -- /bin/bash -ec '
        socat UNIX-LISTEN:/run/api/read.sock,fork TCP:127.0.0.1:5088 &
        exec dotnet bin/Debug/net8.0/Nexora.Web.dll'
  fi
  if [[ $dir == */fe ]]; then store=pnpm; load=(pnpm fetch --frozen-lockfile)
  else store=nuget; load=(dotnet restore backend/Nexora.sln); fi
  args+=(--bind "$dir" "$dir" --setenv NUGET_PACKAGES /cache/nuget --setenv npm_config_store_dir /cache/pnpm
    --setenv npm_config_package_import_method copy)
  # Only this phase may add packages, and it reaches nothing but the package hosts. Builds see them read-only.
  [[ $phase != --fetch ]] || exec /usr/bin/bwrap "${args[@]}" --bind "$cache/$store" "/cache/$store" \
    --ro-bind "$job/packages.sock" /run/model "${proxy[@]}" -- "${relay[@]}" "${load[@]}"
  exec /usr/bin/bwrap "${args[@]}" --overlay-src "$cache/$store" --tmp-overlay "/cache/$store" \
    --setenv npm_config_offline true --setenv NODE_OPTIONS --max-old-space-size=4096 --setenv TOKEN_BASE_REF HEAD \
    --setenv VITE_API_BASE_URL https://staging-api.nexoratouch.com -- "$@"
fi

work=$GD2_TICKET_DIR
valid "$work" agent || exit 64
args+=(--bind "$work" "$work" --ro-bind "$work/logs" "$work/logs" --chdir "$work"
  --ro-bind "${work%/agent}/model.sock" /run/model "${proxy[@]}")
if [[ -d $work/repo && ! -e $work/CASE.json ]]; then
  args+=(--ro-bind "$work/repo" "$work/repo")
fi
if [[ $1 == --vendor ]]; then
  [[ $2 == claude || $2 == antigravity ]] || exit 64
  vendor=/data/agent-vendors/$2; shift 2
  args+=(--ro-bind "$vendor/program" "$vendor/program")
  while [[ $1 != -- ]]; do
    [[ $1 == --put && $2 != /* && $2 != *..* ]] || exit 64
    exec {fd}< <(printf %s "$3")
    args+=(--perms 0600 --file "$fd" "$home/$2")
    shift 3
  done
  shift
  while IFS= read -r -d '' file; do
    exec {fd}< "$vendor/login/home/$file"
    args+=(--perms 0600 --file "$fd" "$home/$file")
  done < <(find "$vendor/login/home" -type f -printf '%P\0' 2>/dev/null)
  if [[ -f $vendor/login/env ]]; then
    exec {fd}< <(while IFS= read -r line; do
      [[ $line == CLAUDE_CODE_OAUTH_TOKEN=* || $line == ANTHROPIC_API_KEY=* ]] || exit 64
      printf '%s\0' --setenv "${line%%=*}" "${line#*=}"
    done < "$vendor/login/env")
    args+=(--args "$fd")
  fi
else
  codex=/opt/codex-exec-0.180.0
  args+=(--ro-bind "$codex" "$codex" --dir "$home/.codex" --setenv CODEX_HOME "$home/.codex"
    --ro-bind /run/tg-gd2-codex/auth.json "$home/.codex/auth.json")
  set -- "$codex/node_modules/@openai/codex/bin/codex.js" "$@"
fi
exec /usr/bin/bwrap "${args[@]}" -- "${relay[@]}" "$@"
