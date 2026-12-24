#!/bin/bash
# Load another Agent CLI for Microbig's GĐ2 and GĐ3, beside Codex. Run as root, in a terminal.
#   add-vendor.sh NAME                      load or update a vendor described in vendors/NAME.json
#   add-vendor.sh NAME FILE.json [FOLDER]   any other CLI: its description, and its program when it is not downloaded
#   add-vendor.sh remove NAME
# Admin offers a vendor only after one real run under the restrictions of the services. Nothing changes before that.
set -euo pipefail
umask 022
[ $# -ge 1 ] && [ $# -le 3 ] || { echo "Dùng: add-vendor.sh TÊN [MÔ_TẢ.json [THƯ_MỤC_CHƯƠNG_TRÌNH]] | remove TÊN" >&2; exit 1; }
here=$(cd "$(dirname "$(realpath "$0")")" && pwd)
root=/data/agent-vendors; data=/data/agentfleet/microbig; work=$data/work/vendor-test
settings=/var/lib/microbig-review/decisions/microbig-models.json; catalog=/run/microbig-models/catalog.json
die() { echo "$*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "Cần chạy bằng sudo"
action=load; [ "$1" != remove ] || { action=remove; shift; }
name=${1:-}; label=${name^}
[[ $name =~ ^[a-z][a-z0-9-]{0,30}$ && $name != codex ]] || die "Tên vendor chỉ gồm chữ thường, số và dấu gạch, khác codex"
live=$root/$name; new=$root/.new/$name; login=$new/login
file=$(realpath -m -- "${2:-$here/vendors/$name.json}"); folder=${3:+$(realpath -e -- "$3")}
cd /
! pgrep -f "$live/program" >/dev/null || die "$label đang xử lý một ticket, hãy thử lại sau"

if [ $action = remove ]; then
  [ -e "$live" ] || die "Chưa nạp $label"
  ! jq -e --arg v "$name:" '[.selected[].model | startswith($v)] | any' "$settings" >/dev/null 2>&1 \
    || die "Admin đang chọn model của $label, hãy chọn model khác trước"
  rm -rf "$live" "$new"
  systemctl start microbig-models.service
  echo "Đã gỡ $label."
  exit
fi

[ -e "$file" ] || file=$live/vendor.json
[ -e "$file" ] || die "Chưa có mô tả của $label. Viết một tệp như vendors/claude.json rồi chạy: add-vendor.sh $name TỆP.json"
# The names and efforts are the ones Admin accepts, see _vendor_options in microbig_models.py.
jq -e '(.command | type == "array" and length > 0) and (.output | IN("claude", "antigravity", "codex", "text"))
  and ((.list | type == "array" and length > 0) or (.models | type == "object" and length > 0 and all(to_entries[]; (.key | test("^[A-Za-z0-9._-]{1,90}$"))
    and (.value | type == "array" and length > 0 and all(.[]; IN("low", "medium", "high"))))))' "$file" >/dev/null 2>&1 \
  || die "Mô tả chưa đúng: cần command, output, và list hoặc models với mức low, medium, high"
get() { jq -r "$1 // empty" "$file"; }
words() { jq -r --arg p "$new/program" "$1[]"' | gsub("\\{program\\}"; $p)' "$file"; }
as_service() { # the restrictions of microbig-gd2.service and microbig-gd3.service
  systemd-run --quiet --wait --pipe --collect -p User=tglistener -p Group=tglistener -p SupplementaryGroups=codexapp \
    -p NoNewPrivileges=yes -p CapabilityBoundingSet= -p PrivateTmp=yes -p ProtectSystem=strict -p ProtectHome=yes \
    -p RestrictSUIDSGID=yes -p LockPersonality=yes -p ReadWritePaths="$data" -p Environment="GD2_TICKET_DIR=$work" \
    -p Environment="MICROBIG_VENDORS=$root/.new" -p Environment="GD2_CODEX_BIN=$here/microbig-sandbox.sh" "$@"
}
# The login folder belongs to the services, so root does not write or delete in it.
in_login() { local run=$1; shift; runuser -u tglistener -- bash -c "cd \"\$0\" && { $run; }" "$login" "$@"; }
trap 'rm -rf "$work" "$root/.new/download"' EXIT
rm -rf "$work"; runuser -u tglistener -- mkdir -m 0700 "$work"

echo "1/3 Chương trình"
install -d -m 0755 "$root" "$root/.new" "$new"
install -m 0644 "$file" "$new/vendor.json"
rm -rf "$new/program" "$root/.new/download"; mkdir "$new/program" "$root/.new/download"
if [ -n "$folder" ]; then
  cp -a "$folder/." "$new/program"
elif [ -n "$(get .npm)" ]; then
  # A package may run anything while it installs, so it does that in the sandbox.
  as_service "$here/microbig-sandbox.sh" --run "$work" npm install --no-fund --no-audit --loglevel=error "$(get .npm)" || die "npm chưa cài được $(get .npm)"
  cp -a "$work/node_modules" "$new/program"
else
  url=$(get .download); sum=$(get .checksum); got=$root/.new/download/file
  [[ $url == https://* && $sum =~ ^(sha256|sha512):[0-9a-f]{64,128}$ ]] || die "Mô tả cần npm, hoặc download (https) kèm checksum"
  curl -fL --progress-bar --max-time 900 "$url" -o "$got" || die "Chưa tải được $url"
  echo "${sum#*:}  $got" | "${sum%%:*}sum" --check --quiet || die "Tệp tải về không đúng mã kiểm"
  case $url in
  *.tar.gz | *.tgz) tar xzf "$got" --no-same-owner -C "$new/program" ;;
  *.zip) unzip -q "$got" -d "$new/program" ;;
  *) install -m 0755 "$got" "$new/program/$name" ;;
  esac
fi
chown -R root:root "$new/program"; chmod -R u=rwX,go=rX "$new/program"

echo "2/3 Đăng nhập"
[ -e "$login" ] || { [ -e "$live/login" ] && cp -a "$live/login" "$login"; } || install -d -o tglistener -g tglistener -m 0700 "$login"
old=; [ -z "$(find "$login" -type f -print -quit)" ] || old=" (bỏ trống để giữ đăng nhập cũ)"
[ -z "$(get .login.hint)" ] || get .login.hint
if [ -n "$(get .login.keys)" ]; then
  read -rsp "Dán khóa của $label rồi Enter, khóa không hiện ra$old: " key; echo
  if [ -n "$key" ]; then
    variable=
    while IFS=$'\t' read -r each prefix; do [[ $key != "$prefix"* ]] || { variable=$each; break; }; done \
      < <(jq -r '.login.keys | to_entries[] | [.key, .value] | @tsv' "$file")
    [ -n "$variable" ] || die "Khóa không đúng dạng, phải bắt đầu bằng: $(jq -r '.login.keys | map(.) | join(" hoặc ")' "$file")"
    printf '%s=%s\n' "$variable" "$key" | in_login 'umask 077; cat > env'
    unset key
  elif [ -z "$old" ]; then die "Chưa có khóa"; fi
elif [ -n "$(get .login.command)" ]; then
  answer=m; [ -z "$old" ] || read -rp "Enter để giữ đăng nhập cũ, gõ m rồi Enter để đăng nhập mới: " answer
  if [ -n "$answer" ]; then
    mapfile -t command < <(words .login.command)
    in_login 'rm -rf home; mkdir -m 0700 home'
    runuser -u tglistener -- env MICROBIG_DATA="$data" MICROBIG_VENDORS="$root/.new" GD2_TICKET_DIR="$work" \
      "$here/microbig-sandbox.sh" --vendor "$name" --login -- "${command[@]}" || die "Chưa đăng nhập được"
    # Only the login itself is kept, not the settings and logs a CLI makes on the way.
    mapfile -t keep < <(get '.login.keep[]?')
    for path in "${keep[@]}"; do [ -s "$login/home/$path" ] || die "Chưa đăng nhập xong: thiếu $path"; done
    [ ${#keep[@]} = 0 ] || in_login 'cd home && find . -type f -print0 | grep -zvxFf <(printf "./%s\n" "$@") | xargs -0r rm -f --' "${keep[@]}"
  fi
fi

if [ -n "$(get .list)" ]; then
  # The models this account really has, one `model-effort` per line.
  mapfile -t command < <(words .list)
  models=$(as_service -p Environment="MICROBIG_DATA=$data" "$here/microbig-sandbox.sh" --vendor "$name" -- "${command[@]}" < /dev/null \
    | jq -Rnc 'reduce (inputs | capture("^(?<model>[A-Za-z0-9._-]{1,90})-(?<effort>low|medium|high)(\\s|$)")) as $row ({}; .[$row.model] += [$row.effort])') || true
  [[ ${models:-} == '{"'* ]] || die "Chưa lấy được danh sách model của $label, có thể chưa đăng nhập xong"
  jq --argjson models "$models" '.models = $models' "$file" > "$new/vendor.json"
fi

echo "3/3 Chạy thử một lượt thật, tối đa 4 phút"
as_service -p Environment="MICROBIG_DATA=$data" -p Environment=PLAYWRIGHT_BROWSERS_PATH=/opt/agentfleet/gd2/browsers \
  /opt/agentfleet/gd2/node "$here/vendor-agent.mjs" "$name" "$work" || die "Chưa nạp $label, các model đang dùng giữ nguyên. Chạy lại lệnh này để thử lại."
rm -rf "$root/.old"; mkdir "$root/.old"
[ ! -e "$live" ] || mv "$live" "$root/.old/$name"
mv "$new" "$live"; rm -rf "$root/.old"
systemctl start microbig-models.service
jq -e --arg v "$name:" '.options | keys | any(startswith($v))' "$catalog" >/dev/null || die "Đã nạp $label nhưng Admin chưa nhận danh sách model"
echo "Đã nạp $label. Mở phần chọn model của Microbig trên Admin để dùng."
