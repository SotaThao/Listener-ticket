"""Legacy import alias. Start the service with tg_triage.gd2_session."""
import sys

from . import gd2_session

if __name__ == "__main__":
    raise SystemExit("Use tg_triage.gd2_session")

sys.modules[__name__] = gd2_session
