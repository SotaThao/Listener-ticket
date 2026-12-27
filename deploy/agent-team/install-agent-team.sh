#!/bin/bash
# Cài và quản lý gói Agent system (agent-team) trên máy chủ Linux, đứng cạnh hệ cũ.
# Không sửa, không khởi động lại và không ghi vào tệp nào của hệ cũ (tg-triage*, microbig-*, tg-gd2*).
# Chạy bằng root từ bản giải nén của kho mã nguồn.
#   install [--dia-chi <IPv4>] [--cong-admin 8788] [--cong-may 8790]
#   enable
#   rollback
#   disable
#   status
#   remove
set -euo pipefail
umask 022

SRC=$(cd "$(dirname "$(realpath "$0")")/../.." && pwd)
cd /

OPT_DIR=/opt/agent-team
RELEASES_DIR=$OPT_DIR/releases
CURRENT_LINK=$OPT_DIR/current
PREVIOUS_LINK=$OPT_DIR/previous
STAGED_LINK=$OPT_DIR/staged

ETC_DIR=/etc/agent-team
SETTINGS_FILE=$ETC_DIR/settings.json
ADMIN_TOML=$ETC_DIR/admin.toml
SECRETS_DIR=$ETC_DIR/secrets
ADMIN_PASSWD=$SECRETS_DIR/admin-password

DATA_DIR=/data/agent-team
HOME_DIR=$DATA_DIR/.home
BACKUPS_DIR=$DATA_DIR/backups

UNITS_DIR=/etc/systemd/system
TMPFILES_DST=/etc/tmpfiles.d/agent-team.conf
LOCK_FILE=/run/agent-team-install.lock

UNIT_BOT=agent-team.service
UNIT_ADMIN=agent-team-admin.service

NODE_DIR=/opt/microbig-tools
NODE_BIN=$NODE_DIR/bin/node
PYTHON_BIN=/usr/bin/python3
GD2_DIR=/opt/agentfleet/gd2
VENV_DIR=/opt/agentfleet/listener/.venv
MODELS_FILE=/var/lib/microbig-review/decisions/microbig-models.json

MIN_DISK_KB=524288
KEEP_BACKUPS=5

die() {
  printf '%s\n' "$*" >&2
  exit 1
}

usage() {
  cat >&2 <<'EOF'
Cách dùng:
  install [--dia-chi <IPv4>] [--cong-admin 8788] [--cong-may 8790]
  enable
  rollback
  disable
  status
  remove
EOF
  exit 2
}

acquire_lock() {
  exec 9>"$LOCK_FILE"
  if ! flock -n 9; then
    die "Đang có một lệnh agent-team khác chạy cùng lúc (khóa: $LOCK_FILE). Hãy đợi lệnh đó kết thúc."
  fi
}

require_root() {
  [ "$(id -u)" -eq 0 ] || die "Cần chạy bằng root (dùng sudo)."
}

# Trả về "loopback" hoặc "tailscale" nếu IPv4 hợp lệ, khác 0 nếu không hợp lệ.
classify_ipv4() {
  "$PYTHON_BIN" - "$1" <<'PY'
import ipaddress, sys
try:
    addr = ipaddress.IPv4Address(sys.argv[1])
except ValueError:
    raise SystemExit(1)
if addr.is_loopback:
    print("loopback")
elif addr in ipaddress.IPv4Network("100.64.0.0/10"):
    print("tailscale")
else:
    raise SystemExit(1)
PY
}

valid_port() {
  [[ $1 =~ ^[0-9]{1,5}$ ]] && [ "$1" -ge 1024 ] && [ "$1" -le 65535 ]
}

find_agentfleet_common() {
  local match
  for match in "$VENV_DIR"/lib/python*/site-packages/agentfleet_common; do
    if [ -d "$match" ] && [ -f "$match/__init__.py" ]; then
      printf '%s\n' "$match"
      return 0
    fi
  done
  if [ -x "$VENV_DIR/bin/python" ]; then
    local resolved
    resolved=$("$VENV_DIR/bin/python" -B -c 'import os, agentfleet_common; print(os.path.dirname(os.path.realpath(agentfleet_common.__file__)))' 2>/dev/null || true)
    if [ -n "$resolved" ] && [ -d "$resolved" ] && [ -f "$resolved/__init__.py" ]; then
      printf '%s\n' "$resolved"
      return 0
    fi
  fi
  return 1
}

# In đường dẫn của Telethon và các gói nó cần trong môi trường Python của hệ cũ, kèm thư mục .dist-info.
# Thiếu gói nào thì in tên gói đó ra stderr và trả về khác 0.
find_telethon() {
  "$PYTHON_BIN" -I -B - "$VENV_DIR"/lib/python*/site-packages <<'PY'
import importlib.metadata as md, os, re, sys

found, missing = [], []
for name in ("telethon", "pyaes", "rsa", "pyasn1"):
    for site in sys.argv[1:]:
        dist = next(iter(md.distributions(name=name, path=[site])), None)
        package = os.path.join(site, name)
        info = os.fspath(dist._path) if dist else ""
        if info.endswith(".dist-info") and os.path.isfile(os.path.join(package, "__init__.py")):
            if name == "telethon" and not ((1, 45) <= tuple(int(n) for n in re.findall(r"\d+", dist.version)[:2]) < (2,)):
                missing.append(f"telethon từ 1.45 đến dưới 2 (đang có {dist.version})")
            found += [package, info]
            break
    else:
        missing.append(name)
if missing:
    print(", ".join(missing), file=sys.stderr)
    raise SystemExit(1)
print("\n".join(found))
PY
}

# Kiểm tra cổng còn trống hoặc chỉ đang do đúng dịch vụ agent-team* của chính mình giữ.
check_port_free() {
  local addr=$1 port=$2 owner_unit=$3
  "$PYTHON_BIN" - "$addr" "$port" "$owner_unit" <<'PY'
import errno, ipaddress, os, socket, struct, sys

addr, port_s, owner_unit = sys.argv[1], sys.argv[2], sys.argv[3]
port = int(port_s)

sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
try:
    sock.bind((addr, port))
    raise SystemExit(0)
except OSError as exc:
    if exc.errno == errno.EADDRNOTAVAIL:
        print(f"Địa chỉ {addr} không tồn tại trên máy này.", file=sys.stderr)
        raise SystemExit(2)
    if exc.errno != errno.EADDRINUSE:
        print(f"Không kiểm tra được cổng {addr}:{port}: {exc.strerror}", file=sys.stderr)
        raise SystemExit(3)
finally:
    sock.close()

target_ip = ipaddress.IPv4Address(addr)
target_hex = f"{struct.unpack('=I', target_ip.packed)[0]:08X}"
inodes = set()
try:
    with open("/proc/net/tcp", "r", encoding="utf-8") as fh:
        next(fh, None)
        for line in fh:
            parts = line.split()
            if len(parts) < 10 or parts[3] != "0A":
                continue
            ip_hex, p_hex = parts[1].split(":")
            if int(p_hex, 16) != port:
                continue
            if ip_hex in ("00000000", target_hex):
                inodes.add(parts[9])
except OSError:
    pass

pids = set()
if inodes:
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        fd_dir = f"/proc/{entry}/fd"
        try:
            for fd in os.listdir(fd_dir):
                try:
                    link = os.readlink(f"{fd_dir}/{fd}")
                except OSError:
                    continue
                if link.startswith("socket:[") and link[8:-1] in inodes:
                    pids.add(entry)
                    break
        except OSError:
            continue

if pids:
    all_ours = True
    for pid in pids:
        try:
            cgroup = open(f"/proc/{pid}/cgroup", "r", encoding="utf-8").read()
        except OSError:
            all_ours = False
            break
        if owner_unit not in cgroup:
            all_ours = False
            break
    if all_ours:
        raise SystemExit(0)

raise SystemExit(1)
PY
}

read_admin_bind() {
  [ -f "$ADMIN_TOML" ] || return 1
  "$PYTHON_BIN" - "$ADMIN_TOML" <<'PY'
import sys, tomllib
with open(sys.argv[1], "rb") as fh:
    data = tomllib.load(fh)
bind = data.get("admin", {}).get("bind")
if not isinstance(bind, str) or ":" not in bind:
    raise SystemExit(1)
print(bind)
PY
}

read_gate_bind() {
  [ -f "$SETTINGS_FILE" ] || return 1
  "$PYTHON_BIN" - "$SETTINGS_FILE" <<'PY'
import json, sys
with open(sys.argv[1], "r", encoding="utf-8") as fh:
    data = json.load(fh)
gate = data.get("cong_may")
if not isinstance(gate, dict) or not gate.get("dia_chi") or not gate.get("cong"):
    raise SystemExit(1)
print(f"{gate['dia_chi']}:{gate['cong']}")
PY
}

existing_parent() {
  local p=$1
  while [ ! -e "$p" ] && [ "$p" != "/" ]; do
    p=$(dirname "$p")
  done
  printf '%s\n' "$p"
}

check_disk_kb() {
  local target=$1 label=$2
  local probe avail
  probe=$(existing_parent "$target")
  avail=$(df -Pk "$probe" | awk 'NR==2 {print $4}')
  if [ -z "$avail" ] || [ "$avail" -lt "$MIN_DISK_KB" ]; then
    local mb=$(( ${avail:-0} / 1024 ))
    printf 'Không đủ chỗ đĩa cho %s (cần ít nhất 512 MB, hiện còn %s MB tại %s). Giải phóng dung lượng trước khi cài.' "$label" "$mb" "$probe"
    return 1
  fi
  return 0
}

# Chạy một lệnh trong hộp cát với đúng giới hạn của agent-team.service.
sandbox_probe() {
  local release_dir=$1 work_dir=$2
  shift 2
  local hidden
  hidden=$(sed -n 's/^InaccessiblePaths=//p' "$release_dir/systemd/$UNIT_BOT")
  [ -n "$hidden" ] || die "Unit $UNIT_BOT thiếu InaccessiblePaths."
  systemd-run --quiet --wait --pipe --collect \
    -p User=tglistener -p Group=tglistener -p SupplementaryGroups=codexapp \
    -p NoNewPrivileges=yes -p CapabilityBoundingSet= -p PrivateTmp=yes \
    -p ProtectSystem=strict -p ProtectHome=yes -p RestrictSUIDSGID=yes -p LockPersonality=yes \
    -p ReadWritePaths=/data/agent-team \
    -p "InaccessiblePaths=$hidden" \
    -p Environment=HOME=/data/agent-team/.home \
    -p Environment=MICROBIG_DATA=/data/agent-team/data \
    -p Environment=GD2_TICKETS_ROOT=/data/agent-team/tickets \
    -p "Environment=GD2_TICKET_DIR=$work_dir" \
    "$release_dir/listener/gd2-native/microbig-sandbox.sh" --run "$work_dir" "$@"
}

self_test_sandbox() {
  local release_dir=$1
  local work_dir=$DATA_DIR/data/work/self-test-$$
  local err=""
  runuser -u tglistener -- mkdir -p "$work_dir"
  # shellcheck disable=SC2016
  if ! sandbox_probe "$release_dir" "$work_dir" node --version >/dev/null; then
    err="Sandbox hoặc Node trong sandbox chưa chạy được."
  elif ! sandbox_probe "$release_dir" "$work_dir" node -e 'require("node:sqlite"); process.exit(process.features.typescript ? 0 : 1)'; then
    err="Node trong sandbox không hỗ trợ node:sqlite hoặc TypeScript."
  elif ! sandbox_probe "$release_dir" "$work_dir" /bin/bash -c '
    for p in /var/lib/agentfleet /var/lib/microbig-review /var/lib/microbig-delivery /etc/agentfleet /etc/tg-triage /etc/agent-team/secrets /run/tg-gd2-codex /var/lib/tg-gd2 /data/agentfleet; do
      [ ! -e "$p" ] || { echo "lộ $p" >&2; exit 1; }
    done
  '; then
    err="Sandbox còn nhìn thấy dữ liệu của hệ cũ hoặc tệp bí mật."
  elif ! sandbox_probe "$release_dir" "$work_dir" node -e '
    const { chromium } = require("/opt/agentfleet/gd2/node_modules/playwright");
    chromium.launch().then(async b => {
      const p = await b.newPage();
      await p.setContent("ok");
      const png = await p.screenshot();
      await b.close();
      if (png.length < 500) process.exit(1);
    }).catch(e => { console.error(e.message); process.exit(1); });
  '; then
    err="Trình duyệt Playwright chưa chạy được trong sandbox."
  fi
  rm -rf "$work_dir"
  if [ -n "$err" ]; then
    printf '%s\n' "$err" >&2
    return 1
  fi
  printf 'Sandbox: ĐẠT (Node, cách ly dữ liệu hệ cũ, trình duyệt Playwright)\n'
}

backup_sqlite() {
  local db=$DATA_DIR/team.sqlite
  [ -f "$db" ] || return 0
  install -d -o tglistener -g tglistener -m 0700 "$BACKUPS_DIR"
  local stamp rand out
  stamp=$(date -u +%Y%m%d-%H%M%S)
  rand=$(od -An -tx1 -N3 /dev/urandom | tr -d ' \n')
  out=$BACKUPS_DIR/team-$stamp-$rand.sqlite
  runuser -u tglistener -- "$PYTHON_BIN" - "$db" "$out" "$BACKUPS_DIR" "$KEEP_BACKUPS" <<'PY'
import glob, os, sqlite3, sys

src_path, dst_path, backup_dir, keep = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
tmp_path = dst_path + ".tmp"
src = sqlite3.connect(src_path, timeout=15)
dst = sqlite3.connect(tmp_path)
try:
    with dst:
        src.backup(dst)
finally:
    dst.close()
    src.close()
os.chmod(tmp_path, 0o600)
os.replace(tmp_path, dst_path)

files = sorted(glob.glob(os.path.join(backup_dir, "team-*.sqlite")), key=os.path.getmtime, reverse=True)
for old in files[keep:]:
    try:
        os.remove(old)
    except OSError:
        pass
PY
  printf 'Đã sao lưu team.sqlite tới %s (giữ %s bản gần nhất).\n' "$out" "$KEEP_BACKUPS"
}

install_units_from_release() {
  local rel=$1
  install -m 0644 "$rel/systemd/agent-team-tmpfiles.conf" "$TMPFILES_DST"
  systemd-tmpfiles --create "$TMPFILES_DST"
  install -m 0644 "$rel/systemd/agent-team.service" "$UNITS_DIR/$UNIT_BOT"
  install -m 0644 "$rel/systemd/agent-team-admin.service" "$UNITS_DIR/$UNIT_ADMIN"
  systemctl daemon-reload
}

wait_healthy() {
  local start_ms=$1 admin_bind=$2
  local main_pid
  for _ in $(seq 1 50); do
    if systemctl is-active --quiet "$UNIT_BOT" && systemctl is-active --quiet "$UNIT_ADMIN"; then
      main_pid=$(systemctl show -p MainPID --value "$UNIT_BOT" 2>/dev/null || echo 0)
      if "$PYTHON_BIN" - "$DATA_DIR/trang-thai.json" "$start_ms" "$main_pid" "$admin_bind" <<'PY'
import http.client, json, sys, time

status_path, start_ms, expected_pid, bind = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
try:
    with open(status_path, "r", encoding="utf-8") as fh:
        st = json.load(fh)
except (OSError, ValueError):
    raise SystemExit(1)

nhip = st.get("nhip")
pid = st.get("pid")
now_ms = int(time.time() * 1000)
if not isinstance(nhip, (int, float)) or nhip < start_ms or (now_ms - nhip) > 15000:
    raise SystemExit(1)
if expected_pid > 0 and pid != expected_pid:
    raise SystemExit(1)

host, port_s = bind.rsplit(":", 1)
conn = http.client.HTTPConnection(host, int(port_s), timeout=2)
try:
    conn.request("GET", "/", headers={"Host": bind})
    r1 = conn.getresponse()
    r1.read()
    if r1.status != 200:
        raise SystemExit(1)
    conn.request("GET", "/api/me", headers={"Host": bind})
    r2 = conn.getresponse()
    r2.read()
    if r2.status != 401:
        raise SystemExit(1)
except OSError:
    raise SystemExit(1)
finally:
    conn.close()
PY
      then
        return 0
      fi
    fi
    sleep 0.5
  done
  return 1
}

print_journal_tail() {
  printf '\n--- Nhật ký gần nhất từ journal ---\n' >&2
  journalctl -u "$UNIT_BOT" -u "$UNIT_ADMIN" -n 50 --no-pager >&2 || true
  printf -- '-----------------------------------\n' >&2
}

cmd_install() {
  local arg_addr="" admin_port=8788 gate_port=8790
  while [ $# -gt 0 ]; do
    case $1 in
      --dia-chi)
        [ $# -ge 2 ] || die "Thiếu giá trị cho --dia-chi"
        arg_addr=$2
        shift 2
        ;;
      --cong-admin)
        [ $# -ge 2 ] || die "Thiếu giá trị cho --cong-admin"
        admin_port=$2
        shift 2
        ;;
      --cong-may)
        [ $# -ge 2 ] || die "Thiếu giá trị cho --cong-may"
        gate_port=$2
        shift 2
        ;;
      *)
        die "Tùy chọn không hợp lệ: $1"
        ;;
    esac
  done

  local missing=()
  local is_root=1
  if [ "$(id -u)" -ne 0 ]; then
    is_root=0
    missing+=("Cần chạy bằng root (chạy lại với: sudo bash deploy/agent-team/install-agent-team.sh install ...)")
  fi

  if [ "$is_root" -eq 1 ]; then
    acquire_lock
  fi

  # 1. Kiểm tra đủ mọi điều kiện TRƯỚC khi ghi bất kỳ tệp/thư mục nào.
  if ! command -v systemctl >/dev/null 2>&1 || ! command -v systemd-run >/dev/null 2>&1 \
      || ! command -v systemd-analyze >/dev/null 2>&1 || [ ! -d /run/systemd/system ]; then
    missing+=("Thiếu systemd đang hoạt động (kiểm tra: systemctl status)")
  fi
  if [ ! -x /usr/bin/bwrap ]; then
    missing+=("Thiếu bubblewrap (/usr/bin/bwrap). Cài bằng: sudo apt-get update && sudo apt-get install -y bubblewrap")
  fi
  if [ ! -x /usr/bin/git ]; then
    missing+=("Thiếu git (/usr/bin/git). Cài bằng: sudo apt-get update && sudo apt-get install -y git")
  fi
  if ! PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin command -v gh >/dev/null 2>&1; then
    missing+=("Thiếu GitHub CLI (gh) trong /usr/bin hoặc /usr/local/bin (bản snap không dùng được). Cài bằng: sudo apt-get update && sudo apt-get install -y gh")
  fi
  local has_python=0
  if [ -x "$PYTHON_BIN" ] && "$PYTHON_BIN" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
    has_python=1
  else
    missing+=("Cần $PYTHON_BIN từ 3.11 trở lên. Cài bằng: sudo apt-get update && sudo apt-get install -y python3")
  fi
  if [ ! -x "$NODE_BIN" ] || ! "$NODE_BIN" -e 'require("node:sqlite")' 2>/dev/null; then
    missing+=("Thiếu Node hỗ trợ node:sqlite tại $NODE_BIN (cài Node 24 vào $NODE_DIR hoặc chạy install-microbig.sh).")
  fi
  local gd2_path
  for gd2_path in "$GD2_DIR/node" "$GD2_DIR/node_modules" "$GD2_DIR/node_modules/playwright" "$GD2_DIR/browsers"; do
    if [ ! -e "$gd2_path" ]; then
      missing+=("Thiếu thành phần sandbox tại $gd2_path (cần cài phần GD2 của hệ cũ trước).")
    fi
  done
  local af_common=""
  if ! af_common=$(find_agentfleet_common); then
    missing+=("Thiếu gói agentfleet_common trong $VENV_DIR (cần môi trường Python của Listener hệ cũ).")
  fi
  local tele_paths="" tele_missing=""
  if [ "$has_python" -eq 1 ] && ! tele_paths=$(find_telethon 2>/dev/null); then
    tele_missing=$(find_telethon 2>&1 >/dev/null || true)
    missing+=("Thiếu gói cho tài khoản Telegram trong $VENV_DIR: $tele_missing.")
  fi
  if ! id -u tglistener >/dev/null 2>&1; then
    missing+=("Thiếu tài khoản tglistener. Tạo bằng: sudo useradd --system --no-create-home --shell /usr/sbin/nologin tglistener")
  fi
  if ! getent group tglistener >/dev/null 2>&1; then
    missing+=("Thiếu nhóm tglistener. Tạo bằng: sudo groupadd --system tglistener")
  fi
  if ! getent group codexapp >/dev/null 2>&1; then
    missing+=("Thiếu nhóm codexapp. Tạo bằng: sudo groupadd --system codexapp")
  fi

  local repo_file
  for repo_file in \
    "$SRC/agent-team/bots/run.mjs" \
    "$SRC/agent-team/core/owner.mjs" \
    "$SRC/listener/gd2-native/microbig-sandbox.sh" \
    "$SRC/listener/src/tg_triage/admin.py" \
    "$SRC/systemd/agent-team.service" \
    "$SRC/systemd/agent-team-admin.service" \
    "$SRC/systemd/agent-team-tmpfiles.conf"; do
    if [ ! -f "$repo_file" ]; then
      missing+=("Thiếu tệp nguồn trong kho mã: $repo_file")
    fi
  done

  if ! valid_port "$admin_port"; then
    missing+=("Cổng --cong-admin không hợp lệ: $admin_port (cần số nguyên từ 1024 đến 65535).")
  fi
  if ! valid_port "$gate_port"; then
    missing+=("Cổng --cong-may không hợp lệ: $gate_port (cần số nguyên từ 1024 đến 65535).")
  fi
  if [ "$admin_port" = "$gate_port" ]; then
    missing+=("Cổng --cong-admin ($admin_port) và --cong-may ($gate_port) không được trùng nhau.")
  fi

  local bind_addr="" addr_kind="" use_gate=0 fallback_loopback=0
  if [ "$has_python" -eq 1 ]; then
    if [ -n "$arg_addr" ]; then
      if addr_kind=$(classify_ipv4 "$arg_addr" 2>/dev/null); then
        bind_addr=$arg_addr
        if [ "$addr_kind" = "tailscale" ]; then
          use_gate=1
        fi
      else
        missing+=("Địa chỉ --dia-chi không hợp lệ: $arg_addr (chỉ chấp nhận loopback 127.0.0.0/8 hoặc Tailscale 100.64.0.0/10).")
      fi
    else
      local ts_ip=""
      if command -v tailscale >/dev/null 2>&1; then
        ts_ip=$(tailscale ip -4 2>/dev/null | head -n 1 || true)
      fi
      if [ -n "$ts_ip" ] && [ "$(classify_ipv4 "$ts_ip" 2>/dev/null || true)" = "tailscale" ]; then
        bind_addr=$ts_ip
        addr_kind=tailscale
        use_gate=1
      else
        bind_addr=127.0.0.1
        addr_kind=loopback
        use_gate=0
        fallback_loopback=1
      fi
    fi
  fi

  # Kiểm tra cổng còn trống (nếu đã có cấu hình cũ thì kiểm theo cấu hình đang dùng).
  if [ "$has_python" -eq 1 ] && [ -n "$bind_addr" ] && valid_port "$admin_port" && valid_port "$gate_port"; then
    local check_admin_addr=$bind_addr check_admin_port=$admin_port
    local existing_admin_bind=""
    if existing_admin_bind=$(read_admin_bind 2>/dev/null); then
      check_admin_addr=${existing_admin_bind%:*}
      check_admin_port=${existing_admin_bind##*:}
    fi
    local rc=0
    check_port_free "$check_admin_addr" "$check_admin_port" "$UNIT_ADMIN" || rc=$?
    if [ "$rc" -eq 1 ]; then
      missing+=("Cổng Admin $check_admin_addr:$check_admin_port đang bận (kiểm tra: sudo ss -ltnp 'sport = :$check_admin_port' hoặc đổi bằng --cong-admin).")
    elif [ "$rc" -ne 0 ]; then
      missing+=("Không dùng được địa chỉ/cổng Admin $check_admin_addr:$check_admin_port.")
    fi

    local check_gate_addr="" check_gate_port=""
    local existing_gate_bind=""
    if existing_gate_bind=$(read_gate_bind 2>/dev/null); then
      check_gate_addr=${existing_gate_bind%:*}
      check_gate_port=${existing_gate_bind##*:}
    elif [ ! -f "$SETTINGS_FILE" ] && [ "$use_gate" -eq 1 ]; then
      check_gate_addr=$bind_addr
      check_gate_port=$gate_port
    fi
    if [ -n "$check_gate_addr" ] && [ -n "$check_gate_port" ]; then
      rc=0
      check_port_free "$check_gate_addr" "$check_gate_port" "$UNIT_BOT" || rc=$?
      if [ "$rc" -eq 1 ]; then
        missing+=("Cổng máy $check_gate_addr:$check_gate_port đang bận (kiểm tra: sudo ss -ltnp 'sport = :$check_gate_port' hoặc đổi bằng --cong-may).")
      elif [ "$rc" -ne 0 ]; then
        missing+=("Không dùng được địa chỉ/cổng máy $check_gate_addr:$check_gate_port.")
      fi
    fi
  fi

  local disk_msg=""
  if ! disk_msg=$(check_disk_kb "$OPT_DIR" "$OPT_DIR"); then
    missing+=("$disk_msg")
  fi
  if ! disk_msg=$(check_disk_kb "$DATA_DIR" "$DATA_DIR"); then
    missing+=("$disk_msg")
  fi

  if [ "${#missing[@]}" -gt 0 ]; then
    printf 'Chưa đủ điều kiện để cài đặt (chưa ghi gì lên máy):\n' >&2
    local item
    for item in "${missing[@]}"; do
      printf '  - %s\n' "$item" >&2
    done
    exit 1
  fi

  if [ "$fallback_loopback" -eq 1 ] && [ ! -f "$SETTINGS_FILE" ]; then
    printf 'Lưu ý: Không tìm thấy địa chỉ Tailscale IPv4. Dùng 127.0.0.1 và không bật cong_may (cổng máy trạm).\n'
  elif [ "$addr_kind" = "loopback" ] && [ ! -f "$SETTINGS_FILE" ]; then
    printf 'Lưu ý: Địa chỉ là loopback (%s), nên không bật cong_may (chỉ bật khi dùng địa chỉ Tailscale).\n' "$bind_addr"
  fi

  # 2. Chép mã nguồn vào thư mục bản mới (không đổi current đang chạy).
  install -d -o root -g root -m 0755 "$OPT_DIR" "$RELEASES_DIR"
  find "$RELEASES_DIR" -maxdepth 1 -mindepth 1 -name '.tmp-*' -exec rm -rf -- {} +

  local stamp short_sha rand rel_id stage rel_dir
  stamp=$(date -u +%Y%m%d-%H%M%S)
  short_sha=$(git -C "$SRC" rev-parse --short=8 HEAD 2>/dev/null || echo "local")
  rand=$(od -An -tx1 -N3 /dev/urandom | tr -d ' \n')
  rel_id="${stamp}-${short_sha}-${rand}"
  stage="$RELEASES_DIR/.tmp-$rel_id"
  rel_dir="$RELEASES_DIR/$rel_id"

  # shellcheck disable=SC2064
  trap "rm -rf '$stage'" EXIT
  install -d -m 0755 "$stage/agent-team" "$stage/listener/gd2-native/vendors" "$stage/listener/src" "$stage/lib" "$stage/systemd"

  local sub
  for sub in bots core machines projects roles step-journal; do
    cp -a "$SRC/agent-team/$sub" "$stage/agent-team/$sub"
  done
  find "$stage/agent-team" -type d \( -name test -o -name __pycache__ \) -exec rm -rf -- {} +

  install -m 0644 "$SRC"/listener/gd2-native/*.mjs "$SRC"/listener/gd2-native/*.md "$SRC/listener/gd2-native/providers.json" "$stage/listener/gd2-native/"
  install -m 0755 "$SRC/listener/gd2-native/microbig-sandbox.sh" "$stage/listener/gd2-native/microbig-sandbox.sh"
  install -m 0644 "$SRC"/listener/gd2-native/vendors/*.json "$stage/listener/gd2-native/vendors/"

  cp -a "$SRC/listener/src/tg_triage" "$stage/listener/src/tg_triage"
  find "$stage/listener/src/tg_triage" -type d -name __pycache__ -exec rm -rf -- {} +

  cp -aL "$af_common" "$stage/lib/agentfleet_common"
  # Telethon cho bots/channels/telegram_user.py, chạy bằng $PYTHON_BIN với PYTHONPATH trỏ tới lib/.
  local tele_path
  while IFS= read -r tele_path; do
    cp -aL "$tele_path" "$stage/lib/"
  done <<<"$tele_paths"
  find "$stage/lib" -type d -name __pycache__ -exec rm -rf -- {} +
  PYTHONPATH="$stage/lib" "$PYTHON_BIN" -B -c 'import telethon, pyaes, rsa, pyasn1' || die "Không nạp được Telethon từ bản phát hành."

  install -m 0644 "$SRC/systemd/agent-team.service" "$stage/systemd/agent-team.service"
  install -m 0644 "$SRC/systemd/agent-team-admin.service" "$stage/systemd/agent-team-admin.service"
  install -m 0644 "$SRC/systemd/agent-team-tmpfiles.conf" "$stage/systemd/agent-team-tmpfiles.conf"

  chown -R root:root "$stage"
  chmod -R u=rwX,go=rX "$stage"
  chmod 0755 "$stage/listener/gd2-native/microbig-sandbox.sh" "$stage/agent-team/bots/run.mjs" "$stage/agent-team/core/owner.mjs"

  # Kiểm tra unit trước khi chốt bản.
  systemd-analyze verify "$stage/systemd/agent-team.service" "$stage/systemd/agent-team-admin.service" \
    || die "Unit systemd không hợp lệ."

  mv "$stage" "$rel_dir"
  trap - EXIT

  # 3. Tạo thư mục dữ liệu và cấu hình (KHÔNG ghi đè nếu đã có).
  install -d -o tglistener -g tglistener -m 0700 "$DATA_DIR" "$HOME_DIR" "$DATA_DIR/data" "$DATA_DIR/data/work"
  install -d -o root -g tglistener -m 0750 "$ETC_DIR" "$SECRETS_DIR"

  if [ ! -f "$SETTINGS_FILE" ]; then
    local tmp_settings="$SETTINGS_FILE.tmp.$$"
    "$PYTHON_BIN" - "$tmp_settings" "$DATA_DIR" "$MODELS_FILE" "$CURRENT_LINK/listener/gd2-native/microbig-sandbox.sh" "$use_gate" "$bind_addr" "$gate_port" <<'PY'
import json, sys

out_path, home, models, sandbox, use_gate, addr, gate_port = sys.argv[1:]
cfg = {
    "home": home,
    "models": models,
    "sandbox": sandbox,
}
if use_gate == "1":
    cfg["cong_may"] = {"dia_chi": addr, "cong": int(gate_port)}
with open(out_path, "w", encoding="utf-8") as fh:
    json.dump(cfg, fh, ensure_ascii=False, indent=2)
    fh.write("\n")
PY
    chown root:tglistener "$tmp_settings"
    chmod 0640 "$tmp_settings"
    mv "$tmp_settings" "$SETTINGS_FILE"
    printf 'Đã tạo %s.\n' "$SETTINGS_FILE"
  else
    printf 'Giữ nguyên cấu hình hiện có: %s.\n' "$SETTINGS_FILE"
  fi

  if [ ! -f "$ADMIN_TOML" ]; then
    local tmp_toml="$ADMIN_TOML.tmp.$$"
    cat >"$tmp_toml" <<EOF
[admin]
bind = "${bind_addr}:${admin_port}"
only_agent_team = true

[secrets]
dir = "${SECRETS_DIR}"
EOF
    chown root:tglistener "$tmp_toml"
    chmod 0640 "$tmp_toml"
    mv "$tmp_toml" "$ADMIN_TOML"
    printf 'Đã tạo %s.\n' "$ADMIN_TOML"
  else
    printf 'Giữ nguyên cấu hình hiện có: %s.\n' "$ADMIN_TOML"
  fi

  # 4. Hỏi mật khẩu Admin nếu chưa có (qua admin-passwd, không lưu mật khẩu dạng rõ).
  if [ ! -f "$ADMIN_PASSWD" ]; then
    printf 'Thiết lập mật khẩu cho trang Admin Agent system:\n'
    PYTHONPATH="$rel_dir/listener/src:$rel_dir/lib" PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 \
      "$PYTHON_BIN" -m tg_triage admin-passwd --out "$ADMIN_PASSWD" \
      || die "Chưa tạo được mật khẩu Admin."
  else
    printf 'Giữ nguyên mật khẩu Admin hiện có: %s.\n' "$ADMIN_PASSWD"
  fi

  # Kiểm tra admin.toml + quyền admin-password qua chính mã bản mới.
  PYTHONPATH="$rel_dir/listener/src:$rel_dir/lib" PYTHONUTF8=1 PYTHONDONTWRITEBYTECODE=1 \
    "$PYTHON_BIN" - "$ADMIN_TOML" <<'PY'
import sys
from tg_triage.config import load_admin_config
cfg = load_admin_config(sys.argv[1])
if cfg is None or not cfg.only_agent_team or not cfg.configured:
    raise SystemExit("Cấu hình admin.toml chưa đầy đủ.")
PY

  # 5. Thử sandbox bằng mã bản mới.
  if ! self_test_sandbox "$rel_dir"; then
    rm -rf "$rel_dir"
    die "Tự kiểm sandbox thất bại; đã dọn bản $rel_id."
  fi

  # 6. Ghi liên kết bản đã cài sẵn (không đụng current đang chạy và không khởi động dịch vụ).
  ln -sfn "$rel_dir" "$STAGED_LINK"
  local effective_bind
  effective_bind=$(read_admin_bind)
  printf 'Đã cài bản %s (chưa bật, chưa đổi current).\n' "$rel_id"
  printf 'Địa chỉ Admin dự kiến: http://%s/\n' "$effective_bind"
  printf 'Bước tiếp theo: sudo bash %s enable\n' "$SRC/deploy/agent-team/install-agent-team.sh"
}

# Chỉ giữ các bản còn được trỏ tới.
prune_releases() {
  local dir link used
  for dir in "$RELEASES_DIR"/*/; do
    dir=$(realpath -e "$dir") || continue
    used=0
    for link in "$CURRENT_LINK" "$PREVIOUS_LINK" "$STAGED_LINK"; do
      [ "$(realpath -e "$link" 2>/dev/null || true)" != "$dir" ] || used=1
    done
    [ "$used" -eq 1 ] || rm -rf "$dir"
  done
}

cmd_enable() {
  require_root
  acquire_lock

  local target=""
  if [ -L "$STAGED_LINK" ] && [ -d "$STAGED_LINK" ]; then
    target=$(realpath -e "$STAGED_LINK")
  elif [ -L "$CURRENT_LINK" ] && [ -d "$CURRENT_LINK" ]; then
    target=$(realpath -e "$CURRENT_LINK")
  else
    die "Chưa cài bản nào. Hãy chạy install trước."
  fi

  [ -f "$SETTINGS_FILE" ] || die "Thiếu $SETTINGS_FILE. Hãy chạy install trước."
  [ -f "$ADMIN_TOML" ] || die "Thiếu $ADMIN_TOML. Hãy chạy install trước."
  [ -f "$ADMIN_PASSWD" ] || die "Thiếu $ADMIN_PASSWD. Hãy chạy install trước."

  local admin_bind
  admin_bind=$(read_admin_bind) || die "Không đọc được admin.bind trong $ADMIN_TOML."

  # Bản để quay về, và bản "previous" cần trả lại nếu bản mới không lên được.
  local old_current="" had_previous=0 kept_previous=""
  if [ -L "$PREVIOUS_LINK" ] && [ -d "$PREVIOUS_LINK" ]; then
    kept_previous=$(realpath -e "$PREVIOUS_LINK")
  fi
  if [ -L "$CURRENT_LINK" ] && [ -d "$CURRENT_LINK" ]; then
    old_current=$(realpath -e "$CURRENT_LINK")
    if [ "$old_current" != "$target" ]; then
      had_previous=1
    elif [ -L "$STAGED_LINK" ] && [ -n "$kept_previous" ] && [ "$kept_previous" != "$target" ]; then
      # Lần enable trước bị ngắt sau khi đã đổi current: bản đang chạy trước đó nằm ở previous.
      old_current=$kept_previous
      had_previous=1
    fi
  fi

  backup_sqlite

  if [ "$had_previous" -eq 1 ]; then
    ln -sfn "$old_current" "$PREVIOUS_LINK"
  fi
  ln -sfn "$target" "$CURRENT_LINK"
  install_units_from_release "$target"

  local start_ms
  start_ms=$("$PYTHON_BIN" -c 'import time; print(int(time.time() * 1000))')

  systemctl enable "$UNIT_BOT" "$UNIT_ADMIN" >/dev/null
  systemctl restart "$UNIT_BOT" "$UNIT_ADMIN" || true

  if ! wait_healthy "$start_ms" "$admin_bind"; then
    printf 'Lỗi: bản %s không lên được sau khi bật.\n' "$(basename "$target")" >&2
    print_journal_tail || true  # printing never stands in the way of what follows
    if [ "$had_previous" -eq 1 ]; then
      printf 'Đang tự quay về bản trước: %s...\n' "$(basename "$old_current")" >&2
      ln -sfn "$old_current" "$CURRENT_LINK"
      if [ -n "$kept_previous" ] && [ "$kept_previous" != "$old_current" ]; then
        ln -sfn "$kept_previous" "$PREVIOUS_LINK"
      else
        rm -f "$PREVIOUS_LINK"
      fi
      rm -f "$STAGED_LINK"
      install_units_from_release "$old_current"
      local rb_ms
      rb_ms=$("$PYTHON_BIN" -c 'import time; print(int(time.time() * 1000))')
      systemctl restart "$UNIT_BOT" "$UNIT_ADMIN" || true
      if wait_healthy "$rb_ms" "$admin_bind"; then
        printf 'Đã tự quay về bản trước %s và cả hai dịch vụ đang chạy bình thường.\n' "$(basename "$old_current")" >&2
      else
        printf 'CẢNH BÁO: đã trỏ lại bản trước %s nhưng dịch vụ chưa lên kịp, hãy kiểm tra journal.\n' "$(basename "$old_current")" >&2
      fi
    else
      systemctl disable --now "$UNIT_BOT" "$UNIT_ADMIN" 2>/dev/null || true
      rm -f "$CURRENT_LINK"
      printf 'Lần bật đầu tiên không thành công, đã tắt cả hai dịch vụ.\n' >&2
    fi
    exit 1
  fi

  if [ -L "$STAGED_LINK" ] && [ "$(realpath -e "$STAGED_LINK" 2>/dev/null || true)" = "$target" ]; then
    rm -f "$STAGED_LINK"
  fi
  prune_releases
  printf 'Đã bật Agent system (bản %s).\n' "$(basename "$target")"
  printf 'Địa chỉ Admin: http://%s/\n' "$admin_bind"
}

cmd_rollback() {
  require_root
  acquire_lock

  [ -L "$PREVIOUS_LINK" ] && [ -d "$PREVIOUS_LINK" ] || die "Không có bản trước (previous) để quay lại."
  local prev admin_bind
  prev=$(realpath -e "$PREVIOUS_LINK")
  admin_bind=$(read_admin_bind) || die "Không đọc được admin.bind trong $ADMIN_TOML."

  backup_sqlite

  ln -sfn "$prev" "$CURRENT_LINK"
  install_units_from_release "$prev"

  local start_ms
  start_ms=$("$PYTHON_BIN" -c 'import time; print(int(time.time() * 1000))')

  systemctl enable "$UNIT_BOT" "$UNIT_ADMIN" >/dev/null
  systemctl restart "$UNIT_BOT" "$UNIT_ADMIN" || true

  if ! wait_healthy "$start_ms" "$admin_bind"; then
    print_journal_tail || true  # printing never stands in the way of what follows
    die "Đã trỏ về bản $(basename "$prev") nhưng dịch vụ chưa lên được."
  fi

  printf 'Đã quay về bản %s.\n' "$(basename "$prev")"
  printf 'Địa chỉ Admin: http://%s/\n' "$admin_bind"
}

cmd_disable() {
  require_root
  acquire_lock
  systemctl disable --now "$UNIT_BOT" "$UNIT_ADMIN" 2>/dev/null || true
  printf 'Đã tắt %s và %s.\n' "$UNIT_BOT" "$UNIT_ADMIN"
}

cmd_status() {
  local cur="(chưa bật)" prev="(không có)" staged="(không có)"
  if [ -L "$CURRENT_LINK" ] && [ -d "$CURRENT_LINK" ]; then
    cur=$(basename "$(realpath -e "$CURRENT_LINK")")
  fi
  if [ -L "$PREVIOUS_LINK" ] && [ -d "$PREVIOUS_LINK" ]; then
    prev=$(basename "$(realpath -e "$PREVIOUS_LINK")")
  fi
  if [ -L "$STAGED_LINK" ] && [ -d "$STAGED_LINK" ]; then
    staged=$(basename "$(realpath -e "$STAGED_LINK")")
  fi

  local bot_state admin_state bot_pid admin_pid admin_bind="(chưa cấu hình)"
  bot_state=$(systemctl is-active "$UNIT_BOT" 2>/dev/null || true)
  admin_state=$(systemctl is-active "$UNIT_ADMIN" 2>/dev/null || true)
  bot_pid=$(systemctl show -p MainPID --value "$UNIT_BOT" 2>/dev/null || echo 0)
  admin_pid=$(systemctl show -p MainPID --value "$UNIT_ADMIN" 2>/dev/null || echo 0)
  if [ -f "$ADMIN_TOML" ]; then
    admin_bind=$(read_admin_bind 2>/dev/null || echo "(không đọc được)")
  fi

  printf 'Bản đang dùng : %s\n' "$cur"
  printf 'Bản trước     : %s\n' "$prev"
  if [ "$staged" != "(không có)" ]; then
    printf 'Bản chờ bật   : %s\n' "$staged"
  fi
  printf 'Bộ chạy       : %s (PID %s)\n' "${bot_state:-unknown}" "$bot_pid"
  printf 'Admin         : %s (PID %s)\n' "${admin_state:-unknown}" "$admin_pid"
  if [[ $admin_bind == *:* ]]; then
    printf 'Địa chỉ Admin : http://%s/\n' "$admin_bind"
  else
    printf 'Địa chỉ Admin : %s\n' "$admin_bind"
  fi

  if [ -f "$DATA_DIR/trang-thai.json" ]; then
    "$PYTHON_BIN" - "$DATA_DIR/trang-thai.json" <<'PY'
import json, sys, time

try:
    with open(sys.argv[1], "r", encoding="utf-8") as fh:
        st = json.load(fh)
except (OSError, ValueError):
    print("Nhịp          : không đọc được trang-thai.json")
    raise SystemExit(0)

nhip = st.get("nhip")
if isinstance(nhip, (int, float)) and nhip > 0:
    age = max(0.0, time.time() - nhip / 1000.0)
    fresh = "còn mới" if age <= 15 else "đã cũ (>15s)"
    print(f"Nhịp          : cách đây {age:.1f}s ({fresh})")
else:
    print("Nhịp          : chưa chạy / đã dừng")

bots = st.get("bot")
if isinstance(bots, dict) and bots:
    print("Các bot:")
    for name, info in bots.items():
        state = info.get("trang_thai", "?") if isinstance(info, dict) else "?"
        restarts = info.get("so_lan_chay_lai", 0) if isinstance(info, dict) else 0
        line = f"  - {name}: {state} (chạy lại {restarts} lần)"
        err = info.get("loi_gan_nhat") if isinstance(info, dict) else None
        if err:
            line += f" · lỗi gần nhất: {err}"
        print(line)
PY
  else
    printf 'Nhịp          : chưa có trang-thai.json\n'
  fi
}

cmd_remove() {
  require_root
  acquire_lock
  systemctl disable --now "$UNIT_BOT" "$UNIT_ADMIN" 2>/dev/null || true
  rm -f "$UNITS_DIR/$UNIT_BOT" "$UNITS_DIR/$UNIT_ADMIN" "$TMPFILES_DST"
  systemctl daemon-reload 2>/dev/null || true
  systemctl reset-failed "$UNIT_BOT" "$UNIT_ADMIN" 2>/dev/null || true
  rm -rf "$OPT_DIR"
  printf 'Đã gỡ dịch vụ và mã nguồn Agent system (%s).\n' "$OPT_DIR"
  printf 'Dữ liệu và cấu hình vẫn được GIỮ NGUYÊN để bạn tự quyết định:\n'
  printf '  - Dữ liệu : %s\n' "$DATA_DIR"
  printf '  - Cấu hình: %s\n' "$ETC_DIR"
}

case ${1:-} in
  install)  shift; cmd_install "$@" ;;
  enable)   shift; [ $# -eq 0 ] || usage; cmd_enable ;;
  rollback) shift; [ $# -eq 0 ] || usage; cmd_rollback ;;
  disable)  shift; [ $# -eq 0 ] || usage; cmd_disable ;;
  status)   shift; [ $# -eq 0 ] || usage; cmd_status ;;
  remove)   shift; [ $# -eq 0 ] || usage; cmd_remove ;;
  *)        usage ;;
esac
