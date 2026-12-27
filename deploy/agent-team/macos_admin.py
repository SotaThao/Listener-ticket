"""Standalone Admin entry point. Do not import the Listener classifier or CLI."""
import os
from pathlib import Path
import sys

from tg_triage import admin
from tg_triage.config import load_admin_config


def main():
    operation, filename = sys.argv[1:]
    config = load_admin_config(filename)
    if os.environ.get("AGENT_TEAM_ONLY") != "1" or not config or not config.only_agent_team:
        raise SystemExit("Cần chế độ only_agent_team.")
    password = config.password_hash_file
    if password != Path(filename).parent / "secrets/admin-password":
        raise SystemExit("Sai thư mục secrets.")
    if operation == "setup" and not password.exists():
        if not sys.stdin.isatty():
            raise SystemExit("Cần terminal riêng để nhập mật khẩu.")
        admin.write_password_hash(password)
        password.chmod(0o600)
    admin._read_password_hash(password)
    if operation == "serve":
        admin.serve(config, None)


if __name__ == "__main__":
    main()
