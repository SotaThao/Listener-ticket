#!/bin/bash
# Keep Chromium off the host network even for protocols Playwright cannot intercept.
set -euo pipefail
base=/opt/agentfleet/gd2/browsers
bin=("$base"/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell)
[[ ${#bin[@]} == 1 && -x ${bin[0]} ]] || exit 64
exec /usr/bin/bwrap --die-with-parent --unshare-all --new-session --clearenv --cap-drop ALL \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
  --ro-bind "$base" "$base" --ro-bind /etc/fonts /etc/fonts --ro-bind /etc/ld.so.cache /etc/ld.so.cache \
  --ro-bind-try /var/cache/fontconfig /var/cache/fontconfig --dev /dev --proc /proc --tmpfs /tmp \
  --setenv HOME /tmp --setenv LANG C.UTF-8 --chdir /tmp -- "${bin[0]}" "$@"
