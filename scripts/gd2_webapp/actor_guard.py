"""Check the real process and accessible mounts before any privileged rehearsal step."""
import os
from pathlib import Path
import socket


def guard(uid, *, listener_socket=True):
    own, groups = {994: (972, {972, 971, 948}), 966: (942, {942}), 967: (943, {943})}[uid]
    if (os.getresuid() != (uid,) * 3 or os.getresgid() != (own,) * 3 or not set(os.getgroups()) <= groups
            or os.getpid() != 1 or [n for _, n in socket.if_nameindex()] != ["lo"]
            or os.getenv("CREDENTIALS_DIRECTORY")):
        raise ValueError("actor identity")
    proc = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines() if ":" in line)
    if int(proc["NoNewPrivs"]) != 1 or any(int(proc[k], 16) for k in ("CapEff", "CapPrm", "CapAmb", "CapInh")):
        raise ValueError("actor privileges")
    for f in os.listdir("/proc/self/fd"):
        if int(f) >= 3 and os.path.exists("/proc/self/fd/" + f):
            raise ValueError("unexpected descriptor")
    access = {"/ipc/evidence.sock": 994 if listener_socket else None, "/qa/cases.json": 994, "/case/node": 966,
              "/web/reference": 967, "/web/storage.py": 967, "/web/play.py": 966,
              "/etc/agentfleet": None, "/home/startechai": None, "/var/lib/agentfleet": None}
    if any(os.access(p, os.R_OK) != (owner == uid) for p, owner in access.items()):
        raise ValueError("unexpected read access")
    for folder in ("/data/agentfleet/gd2-w4ip-receipts", "/data/agentfleet/gd2-evidence"):
        if os.access(folder, os.R_OK | os.X_OK) != (uid == 967):
            raise ValueError("storage access")
    if os.access("/state", os.W_OK) != (uid == 994):
        raise ValueError("database access")
