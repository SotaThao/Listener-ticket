#!/bin/bash
# Connect another Agent CLI for Microbig's GĐ2 and GĐ3, beside Codex. Admin runs it through vendor_connect.py;
# as root in a terminal it does the same:
#   add-vendor.sh NAME                      connect or update a vendor of vendors/NAME.json, or a provider of
#                                           providers.json, which OpenCode calls with one key
#   add-vendor.sh NAME FILE.json [FOLDER]   any other CLI: its description, and its program when it is not downloaded
#   add-vendor.sh remove NAME
#   add-vendor.sh bot-key                   the bot got a new DeepSeek key: hand it on, see microbig-bot-key.path
# Admin offers a vendor once it is signed in and its models are known. Nothing changes before that.
set -euo pipefail
umask 022
[ $# -ge 1 ] && [ $# -le 3 ] || { echo "Dùng: add-vendor.sh TÊN [MÔ_TẢ.json [THƯ_MỤC_CHƯƠNG_TRÌNH]] | remove TÊN" >&2; exit 1; }
here=$(cd "$(dirname "$(realpath "$0")")" && pwd)
root=/data/agent-vendors; data=/data/agentfleet/microbig; work=$data/work/vendor-login; tmp=$root/.new/.tmp
settings=/var/lib/microbig-review/decisions/microbig-models.json; chosen=/etc/tg-triage/secrets; catalog=/run/microbig-models/catalog.json
py=${VENDOR_PYTHON:-/opt/agentfleet/listener/.venv/bin/python}; [ -x "$py" ] || py=python3
die() { echo "$*" >&2; exit 10; } # 10 tells vendor_connect.py that the last line is meant for the person
[ "$(id -u)" = 0 ] || die "Cần chạy bằng sudo"
# The key the bot itself calls DeepSeek with. Its scope says whose key it is: the bot may use another provider.
bot_key() { jq -er 'select((.scope | type == "string") and (.scope | test("^deepseek\\|https://api\\.deepseek\\.com(?:/|$)"))) | .key | select(test("^[!-~]+$"))' "$chosen/model-key.json" 2>/dev/null; }
if [ "$1" = bot-key ]; then
  exec {lock}< "$here/add-vendor.sh"; flock $lock # after a connection that is being made, which may use the old key
  login=$root/deepseek/login
  [ -e "$login/bot" ] || exit 0 # not connected, or with a key of its own
  if ! key=$(bot_key); then
    runuser -u tglistener -- rm -f "$login/bot"
    echo "Bot không còn khóa DeepSeek; đã tắt đồng bộ tự động và giữ khóa cũ của DeepSeek."
    exit 0
  fi
  # A run that starts now reads the old file or the new one, never half of it.
  printf 'DEEPSEEK_API_KEY=%s\n' "$key" | runuser -u tglistener -- bash -c 'umask 077; cd "$0" && cat > env.new && mv env.new env' "$login"
  echo "Đã chuyển khóa mới của bot cho DeepSeek."
  exit
fi
action=load; [ "$1" != remove ] || { action=remove; shift; }
name=${1:-}; label=${name^}
[[ $name =~ ^[a-z][a-z0-9-]{0,30}$ && $name != codex ]] || die "Tên vendor chỉ gồm chữ thường, số và dấu gạch, khác codex"
live=$root/$name; new=$root/.new/$name; login=$new/login
said=$(jq -r '.label // empty' "$live/vendor.json" 2>/dev/null) || true; label=${said:-$label}
file=$(realpath -m -- "${2:-$here/vendors/$name.json}"); folder=${3:+$(realpath -e -- "$3")}
cd /
exec {lock}< "$here/add-vendor.sh"; flock -w 12 $lock || die "Đang kết nối hoặc kiểm tra hạn mức một vendor khác, hãy đợi xong rồi thử lại"
idle() { # tg-vendor-quota.service runs a CLI for some seconds
  local try
  for try in {1..10}; do pgrep -f "$live/program" >/dev/null || return 0; sleep 1; done
  die "$label đang xử lý một ticket, hãy thử lại sau"
}
idle

if [ $action = remove ]; then
  [ -e "$live" ] || die "Chưa kết nối $label"
  uses() { jq -e --arg v "$name:" "[$2 | .model? // \"\" | startswith(\$v)] | any" "$1" >/dev/null 2>&1; }
  ! uses "$settings" '.selected[]?' || die "GĐ2 hoặc GĐ3 đang dùng model của $label, hãy chọn model khác trước"
  ! uses "$chosen/assistant-limits" '.[]?' || die "Phần dự phòng khi đọc tin đang dùng model của $label, hãy chọn model khác trước"
  ! uses "$chosen/assistant-models" '.primary?' || die "Phần đọc tin đang dùng model của $label, hãy chọn model khác trước"
  # The second model of the Assistant only counts until GĐ2 has common models.
  jq -e '.selected | has("analysis_fallback")' "$settings" >/dev/null 2>&1 || ! uses "$chosen/assistant-models" '.fallback?' \
    || die "GĐ2 đang dùng model của $label làm dự phòng, hãy chọn model khác trước"
  ! grep -qE "(^|\| )$name:" "$chosen/codex-model" 2>/dev/null \
    || die "Code Repro đang dùng model của $label, hãy chọn model khác trước"
  rm -rf "$live" "$new"
  systemctl start microbig-models.service || die "Đã gỡ $label nhưng Admin chưa cập nhật được danh sách model"
  [ ! -e "$catalog" ] || ! jq -e --arg v "$name:" '.options | keys | any(startswith($v))' "$catalog" >/dev/null 2>&1 \
    || die "Đã gỡ $label nhưng danh sách model của Admin vẫn còn $label"
  echo "Đã gỡ $label."
  exit
fi

in_login() { local run=$1; shift; runuser -u tglistener -- bash -c "cd \"\$0\" && { $run; }" "$login" "$@"; } # its owner is the services, not root
signing=
clean_up() {
  rm -rf "$work" "$tmp"
  # A sign-in counts once everything is done. The login in use stays as it is.
  [ -z "$signing" ] || { in_login 'find . -mindepth 1 -delete' && rmdir "$login"; }
}
trap clean_up EXIT; trap 'exit 143' INT TERM HUP
install -d -m 0755 "$root" "$root/.new" "$new"; rm -rf "$tmp" "$work"; mkdir "$tmp"
runuser -u tglistener -- mkdir -m 0700 "$work"

if [ ! -e "$file" ] && jq -e --arg id "$name" '.providers[$id]' "$here/providers.json" >/dev/null 2>&1; then
  file=$tmp/vendor.json
  jq --arg id "$name" '.providers[$id] as [$label, $key] | .description + {$label, login: {keys: {($key): ""}}}' "$here/providers.json" > "$file"
fi
[ -e "$file" ] || file=$live/vendor.json
[ -e "$file" ] || die "Chưa có mô tả của $label. Viết một tệp như vendors/claude.json rồi chạy: add-vendor.sh $name TỆP.json"
# The names and efforts are the ones Admin accepts, see _vendor_options in microbig_models.py. No effort: the CLI takes none.
jq -e '(.command | type == "array" and length > 0) and (.output | IN("claude", "antigravity", "codex", "opencode", "text"))
  and (.list // .catalog // (.models | type == "object" and length > 0 and all(to_entries[]; (.key | test("^[A-Za-z0-9._:/@~-]{1,90}$"))
    and (.value | type == "array" and all(.[]; IN("low", "medium", "high"))))))' "$file" >/dev/null 2>&1 \
  || die "Mô tả chưa đúng: cần command, output, và list, catalog hoặc models với mức low, medium, high"
get() { jq -r "$1 // empty" "$file"; }
words() { jq -r --arg p "$new/program" "$1[]"' | gsub("\\{program\\}"; $p)' "$file"; }
said=$(get .label); label=${said:-$label}
as_service() { # the restrictions of microbig-gd2.service and microbig-gd3.service
  systemd-run --quiet --wait --pipe --collect -p User=tglistener -p Group=tglistener -p SupplementaryGroups=codexapp \
    -p NoNewPrivileges=yes -p CapabilityBoundingSet= -p PrivateTmp=yes -p ProtectSystem=strict -p ProtectHome=yes \
    -p RestrictSUIDSGID=yes -p LockPersonality=yes -p RuntimeMaxSec=900 -p ReadWritePaths="$data" -p Environment="GD2_TICKET_DIR=$work" \
    -p Environment="MICROBIG_DATA=$data" -p Environment="MICROBIG_VENDORS=$root/.new" "$here/microbig-sandbox.sh" "$@" {lock}<&- # a CLI may leave something running
}

unpack_tgz() {
  "$py" -I -B - "$1" "$2" <<'PY'
import os
from pathlib import Path
import sys
import tarfile

MAX_ENTRIES = 5000
MAX_BYTES = 1024 * 1024 * 1024
CHUNK = 1024 * 1024

archive, dest_arg = sys.argv[1], sys.argv[2]
dest = Path(dest_arg).resolve(strict=True)
if not dest.is_dir():
    raise SystemExit("destination is not a directory")


def safe_rel(raw):
    if not raw or "\x00" in raw or any(ord(c) < 32 or ord(c) == 127 for c in raw):
        raise SystemExit("invalid archive path")
    if raw.startswith("/") or "\\" in raw:
        raise SystemExit("unsafe archive path")
    parts = [p for p in raw.split("/") if p and p != "."]
    if any(p == ".." for p in parts):
        raise SystemExit("path traversal in archive")
    return parts


def ensure_dir(parts):
    cur = dest
    for part in parts:
        cur = cur / part
        if cur.is_symlink():
            raise SystemExit("symlink in destination path")
        if cur.exists():
            if not cur.is_dir():
                raise SystemExit("non-directory blocks directory")
        else:
            cur.mkdir(mode=0o755)
        os.chmod(cur, 0o755)
    if not cur.resolve(strict=True).is_relative_to(dest):
        raise SystemExit("destination escape")
    return cur


entries = 0
total = 0
files = 0
with tarfile.open(archive, "r:gz") as tf:
    for member in tf:
        entries += 1
        if entries > MAX_ENTRIES:
            raise SystemExit("too many archive entries")
        if member.isdir():
            parts = safe_rel(member.name)
            if parts:
                ensure_dir(parts)
            continue
        if not member.isreg():
            raise SystemExit("unsupported archive entry type")
        parts = safe_rel(member.name)
        if not parts:
            raise SystemExit("invalid file path")
        parent = ensure_dir(parts[:-1])
        target = parent / parts[-1]
        if target.is_symlink() or target.exists():
            raise SystemExit("duplicate or conflicting archive entry")
        mode = 0o755 if (member.mode & 0o111) else 0o644
        src = tf.extractfile(member)
        if src is None:
            raise SystemExit("unreadable archive entry")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
        with src:
            fd = os.open(target, flags, mode)
            try:
                with os.fdopen(fd, "wb") as out:
                    while True:
                        block = src.read(CHUNK)
                        if not block:
                            break
                        total += len(block)
                        if total > MAX_BYTES:
                            raise SystemExit("archive exceeds size limit")
                        out.write(block)
            except BaseException:
                target.unlink(missing_ok=True)
                raise
        os.chmod(target, mode)
        files += 1
if files < 1:
    raise SystemExit("archive contains no regular files")
PY
}

echo "1/2 Chương trình"
release() { jq -c '[.download, .checksum, .npm]' "$1/vendor.json" 2>/dev/null; }
wanted=$(jq -c '[.download, .checksum, .npm]' "$file")
if [ -n "$folder" ] || [ "$(release "$new")" != "$wanted" ]; then rm -rf "$new/program" "$new/vendor.json"; fi
# Providers share the program of OpenCode. A vendor without a checksum may only keep its own.
for same in "$live" "$root"/*; do
  [ "$(release "$same")" != "$wanted" ] || { [ "$same" != "$live" ] && [ -z "$(get .checksum)" ]; } || break
  same=
done
mkdir -p "$new/program"
if [ -e "$new/vendor.json" ]; then
  : # the last run had it complete
elif [ -n "$folder" ]; then
  cp -a "$folder/." "$new/program"
elif [ -n "$same" ]; then
  cp -al "$same/program/." "$new/program" # links take no room, and nobody writes to a program
elif [ -n "$(get .npm)" ]; then
  # A package may run anything while it installs, so it does that in the sandbox.
  as_service --run "$work" npm install --no-fund --no-audit --loglevel=error "$(get .npm)" < /dev/null || die "Máy chủ chưa cài được chương trình của $label. Hãy thử lại sau."
  cp -a "$work/node_modules" "$new/program"
else
  url=$(get .download); sum=$(get .checksum); got=$tmp/file
  [[ $url == https://* && $sum =~ ^(sha256|sha512):[0-9a-f]{64,128}$ ]] || die "Mô tả cần npm, hoặc download (https) kèm checksum"
  curl -fL --progress-bar --max-time 900 "$url" -o "$got" || die "Máy chủ chưa tải được chương trình của $label. Hãy thử lại sau."
  echo "${sum#*:}  $got" | "${sum%%:*}sum" --check --quiet || die "Chương trình tải về của $label không đúng mã kiểm nên không dùng."
  case $url in
  *.tar.gz | *.tgz) unpack_tgz "$got" "$new/program" || die "Máy chủ chưa giải nén được chương trình của $label. Hãy thử lại sau." ;;
  *.zip) unzip -q "$got" -d "$new/program" || die "Máy chủ chưa giải nén được chương trình của $label. Hãy thử lại sau." ;;
  *) install -m 0755 "$got" "$new/program/$name" ;;
  esac
fi
chown -R root:root "$new/program"; chmod -R u=rwX,go=rX "$new/program"
install -m 0644 "$file" "$new/vendor.json" # last: it says that the program is complete

echo "2/2 Đăng nhập"
[ ! -e "$login" ] || { in_login 'find . -mindepth 1 -delete' && rmdir "$login"; } # left by a run that was cut off
{ [ -e "$live/login" ] && cp -a "$live/login" "$login"; } || install -d -o tglistener -g tglistener -m 0700 "$login"
mapfile -t keep < <(get '.login.keep[]?')
signed_in() { # with a key, or with every file the CLI needs; some of those are empty
  local path
  [ ! -s "$login/env" ] || return 0
  [ -n "$(find "$login/home" -type f -print -quit 2>/dev/null)" ] || return 1
  for path in "${keep[@]}"; do [ -f "$login/home/$path" ] || return 1; done
}
auth=$(jq -r '.auth // empty' "$live/vendor.json" 2>/dev/null || true)
keys=$(get .login.keys); by_link=$(get .login.command); old=; ! signed_in || old=1
if [ -n "$keys$by_link" ]; then
  # One line decides: a key, `m` for a new sign-in, `bot` for the bot's own key, or nothing to keep the login there is.
  [ -z "$(get .login.hint)" ] || get .login.hint
  shared=; [ "$name" != deepseek ] || shared=$(bot_key) || true
  ask=${keys:+"Dán khóa của $label, khóa không hiện ra. "}${by_link:+"Gõ m để đăng nhập trên trang của $label. "}${shared:+"Gõ bot để dùng khóa $label của bot. "}${old:+"Bỏ trống để giữ đăng nhập cũ. "}
  read -rsp "${ask}Rồi Enter: " answer || true; echo
  if [ -z "$answer$old" ]; then [ -n "$by_link" ] || die "Chưa có khóa"; answer=m; fi
  [ -z "$answer" ] || { signing=1; in_login 'rm -rf env home bot'; }
  if [ "$answer" = bot ]; then
    [ -n "$shared" ] || die "Bot chưa có khóa $label"
    answer=$shared; in_login 'touch bot'
  fi
  if [ "$answer" = m ] && [ -n "$by_link" ]; then
    auth=login
    mapfile -t command < <(words .login.command)
    # Some CLIs draw their sign-in on a terminal. A wide one keeps links and keys on one line.
    [ "$(get .login.terminal)" != true ] || command=(script -qefc "stty cols 1000 rows 50; $(printf '%q ' "${command[@]}")" /dev/null)
    sign_in() { runuser -u tglistener -- env MICROBIG_DATA="$data" MICROBIG_VENDORS="$root/.new" GD2_TICKET_DIR="$work" \
      "$here/microbig-sandbox.sh" --vendor "$name" --login -- "${command[@]}" {lock}<&-; }
    refused="$label chưa nhận đăng nhập này. Hãy kết nối lại để lấy mã mới."
    in_login 'mkdir -m 0700 home'
    variable=$(get '.login.token // {} | keys[0]'); pattern=$(get '.login.token[]?')
    if [ -n "$variable" ]; then
      # This CLI prints a key for its user to keep.
      { sign_in | tee /dev/fd/3 | grep -aoE "$pattern" | tail -n 1 | sed "s/^/$variable=/" | in_login 'umask 077; cat > env'; } 3>&1 || die "$refused"
      in_login 'rm -rf home'
    else
      sign_in || die "$refused"
      # Only the login itself is kept, not the settings and logs a CLI makes on the way.
      signed_in || { find "$login/home" -type f -printf 'CLI chỉ ghi %P\n'; die "$refused"; }
      [ ${#keep[@]} = 0 ] || in_login 'cd home && find . -type f -print0 | grep -zvxFf <(printf "./%s\n" "$@") | xargs -0r rm -f --' "${keep[@]}"
    fi
  elif [ -n "$answer" ]; then
    auth=key
    variable=
    while IFS=$'\t' read -r each prefix; do [[ $answer != "$prefix"* ]] || { variable=$each; break; }; done \
      < <(jq -r '.login.keys // {} | to_entries[] | [.key, .value] | @tsv' "$file")
    [ -n "$variable" ] || die "Khóa không đúng dạng${keys:+, phải bắt đầu bằng: $(jq -r '.login.keys | map(.) | join(" hoặc ")' "$file")}"
    # A pasted OAuth sign-in token pays through the login, just as one obtained here by link.
    if jq -e --arg v "$variable" '(.login.token // {}) | has($v)' "$file" >/dev/null; then auth=login; fi
    printf '%s=%s\n' "$variable" "$answer" | in_login 'umask 077; cat > env'
  fi
  if [ -n "$signing" ] && [ "$auth" = key ]; then
    rc=0
    runuser -u tglistener -- env HOME=/tmp "$py" -I -B -m tg_triage.vendor_quota --verify "$name" "$login/env" >/dev/null 2>&1 || rc=$?
    case $rc in
    0) ;;
    2) die "$label không chấp nhận khóa này. Hãy kiểm tra lại khóa." ;;
    *) die "Chưa kiểm tra được khóa với $label. Đã giữ nguyên cấu hình cũ, hãy thử lại sau." ;;
    esac
  fi
  unset answer shared
fi

models=$(jq -c '.models // {}' "$file")
model_meta='{}'
if [ -n "$(get .list)" ]; then
  # The models this account really has, one `model-effort` per line.
  mapfile -t command < <(words .list)
  models=$(as_service --vendor "$name" -- "${command[@]}" < /dev/null \
    | jq -Rnc 'reduce (inputs | capture("^(?<model>[A-Za-z0-9._:/@~-]{1,90})-(?<effort>low|medium|high)(\\s|$)")) as $row ({}; .[$row.model] += [$row.effort])') || true
elif [ -n "$(get .catalog)" ]; then
  # A public list of every provider. The CLI gets the part of this one, Admin the models that can do the work:
  # they call tools (DeepSeek also keeps text-only models with metadata so Admin can warn on image slots).
  # Removed first, because the program may be shared.
  rm -f "$new/program/catalog.json"
  { curl -fsSL --max-time 120 "$(get .catalog)" | jq -c --arg id "$name" '{($id): .[$id]}' > "$new/program/catalog.json"; } \
    || die "Máy chủ chưa tải được danh sách model của $label. Hãy thử lại sau."
  models=$(jq -c --arg vendor "$name" '.[].models // {} | with_entries(select(.value | .type == "chat" and .status != "deprecated" and .capabilities.tools.supported == true
    and any(.modalities.output[]?; . == "text") and ($vendor == "deepseek" or any(.modalities.input[]?; startswith("image"))))
    | .value |= [.capabilities.reasoning.effort[]? | select(IN("low", "medium", "high"))])' "$new/program/catalog.json") || true
  model_meta=$(jq -c --arg vendor "$name" '.[].models // {} | with_entries(select(.value | .type == "chat" and .status != "deprecated" and .capabilities.tools.supported == true
    and any(.modalities.output[]?; . == "text") and ($vendor == "deepseek" or any(.modalities.input[]?; startswith("image"))))
    | .value |= {vision: ((.modalities.input // []) | any(startswith("image"))), description: (.description // ""), context: (.limit.context // null)})' "$new/program/catalog.json") || model_meta='{}'
fi
[[ ${models:-} == '{"'* ]] || die "Chưa lấy được danh sách model của $label. Hãy kết nối lại."
jq --argjson models "$models" --argjson meta "${model_meta:-{}}" --arg auth "$auth" \
  '.models = $models | .auth = $auth | if ($meta | length) > 0 then .model_meta = $meta else del(.model_meta) end' \
  "$file" > "$new/vendor.json"

idle # a sign-in takes minutes, so a ticket may have started
trap '' INT TERM HUP # from here on it is connected: too late to stop halfway
rm -rf "$root/.old"; mkdir "$root/.old"
[ ! -e "$live" ] || mv "$live" "$root/.old/$name"
mv "$new" "$live"; signing=; rm -rf "$root/.old"
systemctl start microbig-models.service || die "Đã kết nối $label nhưng Admin chưa cập nhật được danh sách model"
now=$(date +%s)
jq -e --arg v "$name:" --argjson now "$now" '(($now - (.at // 0)) | . >= -60 and . <= 60) and (.options | keys | any(startswith($v)))' "$catalog" >/dev/null \
  || die "Đã kết nối $label nhưng Admin chưa nhận danh sách model mới"
echo "Đã kết nối $label. Chọn model ở trang AI & Provider trên Admin, chạy thử rồi lưu."
