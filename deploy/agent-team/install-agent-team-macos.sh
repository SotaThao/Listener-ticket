#!/bin/bash
# Run as the dedicated, signed-in macOS account. Never install as root.
set -euo pipefail
umask 077
if [[ $(uname -s) != Darwin || $EUID == 0 ]]; then
  echo 'Cần tài khoản macOS đã đăng nhập, không dùng sudo.' >&2
  exit 1
fi
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:/usr/sbin"
here=$(cd "$(dirname "$0")" && pwd -P)
exec python3 -I -B "$here/macos_install.py" "$@"
