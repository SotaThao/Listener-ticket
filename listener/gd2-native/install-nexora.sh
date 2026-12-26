#!/bin/bash
# Run "install" from an unpacked checkout while the native runner is idle. Activation is separate.
# Pins read from https://dotnetcli.blob.core.windows.net/dotnet/release-metadata/8.0/releases.json
# https://registry.npmjs.org/pnpm/10.34.10 (dist.integrity decoded from base64)
# https://nodejs.org/dist/v24.24.0/SHASUMS256.txt
set -euo pipefail
umask 022
src=$(cd "$(dirname "$(realpath "$0")")/../.." && pwd)
native=/opt/agentfleet/gd2/native
code=/opt/agentfleet/gd2/nexora
tools=/opt/nexora-tools
units=/etc/systemd/system
review=/var/lib/nexora-review
work=/data/agentfleet/nexora
dotnet=8.0.428
dotnet_hash=33212bb99a2bf003973d41106c7e8fe94208a12958ff601d4a476be379403c85a7dc9183a6ec64dfb44ded7102965be09f35add1758e68e9251bae7891d7b7bf
pnpm=10.34.10
pnpm_hash=d3f54fd81d194586d220d5aeb3989e627aa3cd0ad8a26162bae2a4a6e0a4178d5e99056d8d33f63034b0633da942c7f59f843baba3716a9837a826c9aaa01e4a
node=24.24.0
node_hash=dde10a3a9dc4b3a942ecd0aef322dd9ed3ad869eebe7988cfba8101efd6ea937

die() { echo "$*" >&2; exit 1; }
[[ $# == 1 && $1 == install && $EUID == 0 && $(uname -m) == x86_64 ]] || die "Cần quyền quản trị trên Linux x64 và lệnh install."
[[ $dotnet_hash =~ ^[a-f0-9]{128}$ && $pnpm_hash =~ ^[a-f0-9]{128}$ && $node_hash =~ ^[a-f0-9]{64}$ ]] || die "Thiếu mã kiểm."
exec 9>/run/lock/nexora-agent-install.lock
flock -n 9 || die "Đang cài đặt."
idle() {
  local unit
  for unit in tg-gd2-native.service nexora-review.service nexora-review-init.service nexora-review.timer nexora-gd3.service; do
    case $(systemctl is-active "$unit") in inactive|failed|unknown) ;; *) die "Dịch vụ chưa dừng: $unit" ;; esac
  done
  for unit in nexora-review.timer nexora-gd3.service; do
    ! systemctl is-enabled --quiet "$unit" || die "Dịch vụ đang bật: $unit"
  done
  [[ ! -e /etc/tg-delivery-nexora/plan.env ]] || die "Cần tắt kế hoạch GĐ2 trước khi cài."
}
idle
id tglistener >/dev/null
for path in /usr/bin/{bwrap,git,socat,flock} /opt/agentfleet/gd2/{node,node_modules/playwright,browsers} \
  /opt/agentfleet/listener/.venv/bin/python /opt/codex-exec-0.180.0 "$native/gd2-runner.mjs"; do
  [[ -e $path ]] || die "Thiếu $path"
done

# Keep the previous files until all tools, code and units have been verified.
tmp=$(mktemp -d /opt/.nexora-install.XXXXXXXX)
targets=()
created=()
rollback() {
  local rc=$? i dest
  trap - EXIT INT TERM
  set +e
  if ((rc)); then
    for ((i=${#targets[@]}-1;i>=0;i--)); do
      dest=${targets[i]}
      if [[ -e $tmp/old.$i ]]; then
        rm -rf -- "$dest"
        mv -- "$tmp/old.$i" "$dest" || { echo "Cần khôi phục $dest từ $tmp/old.$i" >&2; exit 1; }
      elif [[ -f $tmp/new.$i ]]; then rm -rf -- "$dest"; fi
    done
    for ((i=${#created[@]}-1;i>=0;i--)); do rmdir -- "${created[i]}" 2>/dev/null; done
    if ((${#targets[@]})); then systemctl daemon-reload; fi
  fi
  rm -rf -- "$tmp"
  exit "$rc"
}
trap rollback EXIT
trap 'exit 1' INT TERM
replace() {
  local from=$1 dest=$2 i=${#targets[@]}
  [[ ! -L $dest ]] || die "Đích là liên kết: $dest"
  targets+=("$dest")
  if [[ -e $dest ]]; then mv -- "$dest" "$tmp/old.$i"; else touch "$tmp/new.$i"; fi
  mv -- "$from" "$dest"
}
folder() {
  local dir=$1 user=$2 mode=$3
  [[ ! -L $dir ]] || die "Thư mục là liên kết."
  if [[ ! -d $dir ]]; then
    created+=("$dir")
    install -d -o "$user" -g "$user" -m "$mode" "$dir"
  fi
  [[ $(stat -c '%U:%a' "$dir") == "$user:$mode" ]] || die "Sai quyền $dir"
}
download() {
  curl -qfsSL --proto '=https' --proto-redir '=https' --max-time 600 "$1" -o "$tmp/$2"
  if [[ $2 == node ]]; then echo "$3  $tmp/$2" | sha256sum --check --quiet
  else echo "$3  $tmp/$2" | sha512sum --check --quiet; fi
}

download "https://nodejs.org/dist/v$node/node-v$node-linux-x64.tar.gz" node "$node_hash"
download "https://registry.npmjs.org/pnpm/-/pnpm-$pnpm.tgz" pnpm "$pnpm_hash"
download "https://builds.dotnet.microsoft.com/dotnet/Sdk/$dotnet/dotnet-sdk-$dotnet-linux-x64.tar.gz" sdk "$dotnet_hash"
out=$tmp/tools
mkdir -p "$out"/{dotnet,pnpm,bin} "$tmp"/{hook,code/vendors}
tar xzf "$tmp/node" -C "$out" --no-same-owner --strip-components=1 "node-v$node-linux-x64/bin/node"
tar xzf "$tmp/pnpm" -C "$out/pnpm" --no-same-owner --strip-components=1
tar xzf "$tmp/sdk" -C "$out/dotnet" --no-same-owner
ln -s ../pnpm/bin/pnpm.cjs "$out/bin/pnpm"
ln -s ../dotnet/dotnet "$out/bin/dotnet"
export HOME="$tmp" PATH="$out/bin:/usr/bin:/bin" DOTNET_ROOT="$out/dotnet" DOTNET_CLI_TELEMETRY_OPTOUT=1 DOTNET_NOLOGO=1
cd "$tmp"
[[ $(node --version) == "v$node" && $(pnpm --version) == "$pnpm" && $(dotnet --version) == "$dotnet" ]] || die "Sai phiên bản công cụ."
install -m 0644 "$src"/listener/gd2-native/hook/*.{cs,csproj} "$tmp/hook"
printf '%s\n' '<configuration><packageSources><clear /></packageSources></configuration>' > "$tmp/hook/NuGet.Config"
dotnet build "$tmp/hook/NexoraLocal.csproj" -c Release -o "$out/hook" --nologo
chmod -R a=rX "$out"
install -m 0644 "$src"/listener/gd2-native/{*.mjs,*.md,providers.json} "$tmp/code"
install -m 0644 "$src"/listener/gd2-native/vendors/*.json "$tmp/code/vendors"
install -m 0755 "$src"/listener/gd2-native/nexora-{agent,browser}.sh "$tmp/code"
install -m 0644 "$src"/listener/tools/microbig_review/{review,nexora_review}.py "$tmp/code"
for file in "$tmp"/code/*.mjs; do node --check "$file"; done
for file in "$tmp"/code/*.sh; do bash -n "$file"; done
for file in nexora-review{,-init}.service nexora-review.timer nexora-gd3.service; do
  install -m 0644 "$src/systemd/$file" "$tmp/$file"
done
install -m 0644 "$src/systemd/tg-gd2-native.service.d/nexora.conf" "$tmp/nexora.conf"

idle
for dir in "$review" "$review/decisions" "$review/answers" "$review/progress" "$review/progress/gd3" "$work" "$work/work" "$work/cache" "$work/cache/pnpm" "$work/cache/nuget"; do
  folder "$dir" tglistener 700
done
folder "$units/tg-gd2-native.service.d" root 755
replace "$out" "$tools"
replace "$tmp/code" "$code"
for name in gd2-runner.mjs publish.mjs nexora.mjs microbig-workspace.mjs read-plan.mjs; do
  install -m 0644 "$code/$name" "$tmp/$name"
  replace "$tmp/$name" "$native/$name"
done
for file in nexora-review{,-init}.service nexora-review.timer nexora-gd3.service; do
  replace "$tmp/$file" "$units/$file"
done
replace "$tmp/nexora.conf" "$units/tg-gd2-native.service.d/nexora.conf"
systemctl daemon-reload
echo "Đã cài Nexora, chưa bật."
