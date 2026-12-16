"""One ChatGPT quota, shared in the process by classification (decide) and Code Repro.

Both adapters talk to the same Codex App Server under one OAuth account, so one usage limit stops
both. Times are monotonic seconds passed in by the caller (a fake clock in tests); nothing here
reads a clock, does I/O or logs.

Policy (plan D4 / Q2):
- ``note_limited(now)``: a real ``rate_limited`` answer of the App Server, from either adapter,
  blocks both for ``COOLDOWN_S``. Local admission limits (the assistant's own rate limiter or daily
  cap) are not usage-limit evidence and must not be noted here.
- Classification has priority: while it waits on the App Server (``set_decide_waiting(True)``), and
  while the cooldown runs, Code Repro does not start a new case (``repro_may_start``). When the
  cooldown ends classification runs first, because the waiting flag stays set until it has run.
- The caller that sets the waiting flag must clear it in a ``finally``.
"""

import math
import threading


COOLDOWN_S = 900


class AppServerQuota:
    def __init__(self):
        self._lock = threading.Lock()
        self._until = None
        self._decide_waiting = False

    def note_limited(self, now):
        """Block both adapters until ``now + COOLDOWN_S``; a later call never shortens a block."""
        with self._lock:
            until = now + COOLDOWN_S
            if self._until is None or until > self._until:
                self._until = until

    def blocked(self, now):
        with self._lock:
            return self._until is not None and now < self._until

    def remaining(self, now):
        """Whole seconds of cooldown left (0 when not blocked)."""
        with self._lock:
            if self._until is None or now >= self._until:
                return 0
            return math.ceil(self._until - now)

    def set_decide_waiting(self, waiting):
        with self._lock:
            self._decide_waiting = bool(waiting)

    @property
    def decide_waiting(self):
        with self._lock:
            return self._decide_waiting

    def admit_repro(self, now):
        """The atomic admission point of Code Repro: the same decision as ``repro_may_start``, taken under the
        same lock that orders classification's claims (``set_decide_waiting``). Whichever of the two happens
        first wins; a case that was admitted is never preempted, and a claim that landed first is never
        overtaken. It does no I/O and takes no other lock, so it is safe inside a database transaction."""
        with self._lock:
            return not self._decide_waiting and (self._until is None or now >= self._until)

    def repro_may_start(self, now):
        """Code Repro may open a new case only when nobody waits for classification and no cooldown runs."""
        with self._lock:
            if self._decide_waiting:
                return False
            return self._until is None or now >= self._until


# The shared instance both adapters use in production. Tests build their own.
QUOTA = AppServerQuota()
