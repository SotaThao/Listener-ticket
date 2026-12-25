#!/bin/bash
# Agent loops of Microbig (GĐ2 and GĐ3) on the server, beside Nexora's GĐ2, which is not touched.
#   install   keep a copy of the code Microbig runs now, copy code, tools and units, try the sandbox. Nothing starts.
#             Run it before the new Listener package is installed: that package no longer has the old worker.
#   enable    after the new package: hand Microbig over from the old Python GĐ2 worker to the loops.
#   rollback  stop the loops and give Microbig back to the old worker and the old review, on the copy kept by
#             `install`, whatever package is installed. Reports and tickets stay.
# Run as root from an unpacked copy of the repository.
set -euo pipefail
umask 022
src=$(cd "$(dirname "$(realpath "$0")")/../.." && pwd); cd /
state=/var/lib/microbig-review; code=/opt/agentfleet/gd2/microbig; tools=/opt/microbig-tools; units=/etc/systemd/system
old=tg-gd2-project@1498903305.service
review=/usr/local/libexec/microbig-review.py; before=/opt/agentfleet/gd2/microbig-before
python=/opt/agentfleet/listener/.venv/bin/python
# The running GĐ1 and the old GĐ2 worker change their ways as soon as this folder exists, so only `enable` makes it.
folders=/data/agentfleet/gd2/projects; folder=$folders/1498903305; parked=$folders/.1498903305.off
# Microbig's CI runs on Node 24. Ubuntu's own Node lacks TypeScript support, which the unit tests need.
node=24.24.0
node_hash=dde10a3a9dc4b3a942ecd0aef322dd9ed3ad869eebe7988cfba8101efd6ea937
die() { echo "$*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "Cần chạy bằng sudo"

# The same restrictions the units have, so what works here works there.
sandbox() {
  systemd-run --quiet --wait --pipe --collect -p User=tglistener -p Group=tglistener -p SupplementaryGroups=codexapp \
    -p NoNewPrivileges=yes -p CapabilityBoundingSet= -p PrivateTmp=yes -p ProtectSystem=strict -p ProtectHome=yes \
    -p RestrictSUIDSGID=yes -p LockPersonality=yes -p ReadWritePaths=/data/agentfleet/microbig \
    -p Environment=GD2_TICKET_DIR=/data/agentfleet/microbig/work/self-test \
    "$code/microbig-sandbox.sh" --run /data/agentfleet/microbig/work/self-test "$@"
}

self_test() {
  local dir=/data/agentfleet/microbig/work/self-test
  runuser -u tglistener -- mkdir -p "$dir"
  trap 'rm -rf /data/agentfleet/microbig/work/self-test' RETURN
  sandbox npm --version >/dev/null || die "Sandbox hoặc npm chưa chạy được"
  sandbox node -e 'process.exit(process.features.typescript ? 0 : 1)' || die "Node trong sandbox không chạy được TypeScript"
  # shellcheck disable=SC2016
  sandbox /bin/bash -c 'for p in /var/lib/agentfleet /var/lib/microbig-review /var/lib/microbig-delivery /etc/agentfleet \
      /run/tg-gd2-codex /var/lib/tg-gd2 /data/agentfleet/gd2; do [ ! -e "$p" ] || { echo "lộ $p"; exit 1; }; done' \
    || die "Sandbox còn nhìn thấy dữ liệu của Listener"
  sandbox node -e '
    const { chromium } = require("/opt/agentfleet/gd2/node_modules/playwright")
    chromium.launch().then(async b => { const p = await b.newPage(); await p.setContent("ok")
      const png = await p.screenshot(); await b.close(); if (png.length < 500) process.exit(1) })
      .catch(e => { console.error(e.message); process.exit(1) })' || die "Trình duyệt chưa chạy được trong sandbox"
  echo "Sandbox: ĐẠT (npm, trình duyệt, không thấy dữ liệu Listener)"
}

install_tools() {
  [ "$("$tools/bin/node" --version 2>/dev/null)" != "v$node" ] || return 0
  local tmp; tmp=$(mktemp -d)
  curl -fsSL --max-time 300 "https://nodejs.org/dist/v$node/node-v$node-linux-x64.tar.gz" -o "$tmp/node.tgz"
  echo "$node_hash  $tmp/node.tgz" | sha256sum --check --quiet || die "Node tải về không đúng mã kiểm"
  mkdir "$tmp/out"
  tar xzf "$tmp/node.tgz" --no-same-owner --strip-components=1 -C "$tmp/out"
  chown -R root:root "$tmp/out"; chmod -R u=rwX,go=rX "$tmp/out"
  # Libraries installed with another Node are fetched again.
  rm -rf "$tools" /data/agentfleet/microbig/work/deps; mv "$tmp/out" "$tools"; rm -rf "$tmp"
}

package() { "$python" -I -B -c 'import os, tg_triage; print(os.path.dirname(tg_triage.__file__))'; }

# The review runs every minute. Never replace it while it works.
pause_review() {
  systemctl stop microbig-review.timer
  local n
  for n in $(seq 60); do
    case $(systemctl is-active microbig-review.service) in activating | active | deactivating) sleep 5 ;; *) return 0 ;; esac
  done
  systemctl start microbig-review.timer
  return 1
}

keep_old() {
  [ ! -e "$before" ] || return 0
  local package; package=$(package)
  if [ ! -e "$package/project_gd2.py" ] || ! grep -q 'def probe_model' "$review"; then
    die "Gói Listener hoặc microbig-review.py đã là bản mới, không còn bản cũ để giữ cho rollback"
  fi
  rm -rf "$before.new"; install -d -m 0755 "$before.new"
  cp -a "$package" "$before.new/tg_triage"; cp -a "$review" "$before.new/review.py"
  mv "$before.new" "$before"
}

case ${1:-} in
install)
  ! systemctl is-active --quiet microbig-gd2.service microbig-gd3.service || die "Đang chạy, hãy rollback trước"
  for path in /usr/bin/bwrap /usr/bin/git /opt/agentfleet/gd2/node /opt/agentfleet/gd2/node_modules /opt/agentfleet/gd2/browsers \
      /opt/codex-exec-0.180.0 "$units/tg-gd2-codex-auth.service"; do [ -e "$path" ] || die "Thiếu $path"; done
  keep_old
  install_tools
  rm -rf "$code.new"; install -d -m 0755 "$code.new"
  install -m 0644 "$src"/listener/gd2-native/{*.mjs,*.md,providers.json} "$code.new"
  install -m 0755 "$src/listener/gd2-native/microbig-sandbox.sh" "$src/listener/gd2-native/add-vendor.sh" "$code.new"
  install -d -m 0755 "$code.new/vendors"; install -m 0644 "$src"/listener/gd2-native/vendors/*.json "$code.new/vendors"
  rm -rf "$code.old"; [ ! -e "$code" ] || mv "$code" "$code.old"; mv "$code.new" "$code"
  install -m 0644 "$src/systemd/microbig-tmpfiles.conf" /etc/tmpfiles.d/microbig-agent.conf
  systemd-tmpfiles --create /etc/tmpfiles.d/microbig-agent.conf
  install -m 0644 "$src"/systemd/{microbig-{gd2.service,gd3.service,vendors.service,vendors.socket,bot-key.path,bot-key.service},tg-vendor-chat{.socket,@.service}} "$units"
  systemctl daemon-reload
  self_test
  echo "Đã cài, chưa bật."
  ;;
enable)
  [ -e "$code/microbig-gd3.mjs" ] || die "Chưa cài"
  [ -e "$before/review.py" ] || die "Chưa giữ bản cũ, hãy chạy install trước"
  "$python" -I -B -c 'from tg_triage import delivery_files, delivery_flow, delivery_gate, microbig_models as m; m.check_by_job' \
    2>/dev/null || die "Gói Listener chưa có GĐ3, cần cài gói mới trước"
  systemctl cat tg-triage.service | grep -q TG_GD2_FOLDER_SINCE || die "GĐ1 chưa bật tạo thư mục ticket (TG_GD2_FOLDER_SINCE)"
  self_test
  pause_review || die "Agent đang xử lý một ticket, hãy thử lại sau"
  trap 'trap - ERR; bash "$src/listener/gd2-native/install-microbig.sh" rollback; die "Lỗi khi bật, đã quay lại bản cũ"' ERR
  install -m 0755 "$src/listener/tools/microbig_review/review.py" "$review.new"; mv "$review.new" "$review"
  rm -f "$units/microbig-review.service.d/microbig-before.conf" "$units/$old.d/microbig-before.conf"
  install -d -m 0755 "$units/microbig-review.service.d"
  install -m 0644 "$src/systemd/microbig-review.service.d/native.conf" "$units/microbig-review.service.d/native.conf"
  systemctl daemon-reload
  systemctl disable --now "$old" 2>/dev/null || true
  if [ ! -e "$folder" ]; then
    install -d -o tglistener -g tglistener -m 0700 "$folders"
    if [ -e "$parked" ]; then mv "$parked" "$folder"; else install -d -o tglistener -g tglistener -m 0700 "$folder"; fi
    touch "$state/folder-made"
  fi
  # The old worker already answered the tickets that are here. Without this the loop would run every one of them
  # again and write over its answer on the real issue.
  # shellcheck disable=SC2046
  runuser -u tglistener -- env $(sed -n 's/^Environment=\(GD2_\(TICKETS_ROOT\|STATE_FILE\)=.*\)/\1/p' "$units/microbig-gd2.service") \
    /opt/agentfleet/gd2/node "$code/gd2-runner.mjs" --seed-existing
  install -d -o tglistener -g tglistener -m 0700 "$state/jobs"
  systemctl enable --now microbig-gd2.service microbig-gd3.service microbig-vendors.socket microbig-bot-key.path tg-vendor-chat.socket
  sleep 5
  systemctl is-active --quiet microbig-gd2.service
  systemctl is-active --quiet microbig-gd3.service
  systemctl start microbig-review.timer
  trap - ERR
  echo "Đã bật GĐ2 và GĐ3 dạng Agent cho Microbig."
  ;;
rollback)
  [ -e "$before/review.py" ] || die "Không có bản cũ để quay lại"
  pause_review || die "Dịch vụ duyệt đang chạy, hãy thử lại sau"
  systemctl disable --now microbig-gd2.service microbig-gd3.service microbig-vendors.socket microbig-vendors.service microbig-bot-key.path tg-vendor-chat.socket 2>/dev/null || true
  cp -a "$before/review.py" "$review.new"; mv "$review.new" "$review"
  # Both old services see the old package, so a newer one can stay installed for everything else.
  bind="BindReadOnlyPaths=$before/tg_triage:$(package)"
  install -d -m 0755 "$units/microbig-review.service.d" "$units/$old.d"
  printf '[Service]\n%s\n' "$bind" > "$units/microbig-review.service.d/microbig-before.conf"
  printf '[Service]\n%s\nInaccessiblePaths=-/var/lib/microbig-delivery\n' "$bind" > "$units/$old.d/microbig-before.conf"
  # Kept for reading.
  [ ! -d "$state/jobs" ] || mv "$state/jobs" "$state/jobs.$(date +%Y%m%d-%H%M%S)"
  rm -f "$units/microbig-review.service.d/native.conf"
  systemctl daemon-reload
  # Put the switch of GĐ1 back as it was. The tickets inside are kept.
  if [ -e "$state/folder-made" ] && [ -e "$folder" ]; then mv "$folder" "$parked"; rm -f "$state/folder-made"; fi
  systemctl enable "$old"; systemctl restart "$old"
  systemctl start microbig-review.timer
  echo "Đã quay về GĐ2 cũ của Microbig."
  ;;
*) die "Dùng: $0 install | enable | rollback" ;;
esac
