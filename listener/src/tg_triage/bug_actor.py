"""Legacy import alias. Start the service with tg_triage.gd2_browser."""
import sys

from . import gd2_browser

if __name__ == "__main__":
    raise SystemExit("Use tg_triage.gd2_browser")

sys.modules[__name__] = gd2_browser
