"""Every unittest entry point gets a private model-lock directory, including single modules."""
import atexit
import os
import tempfile
from agentfleet_common.model_lock import LOCK_DIR_ENV

_model_lock_directory = tempfile.TemporaryDirectory(prefix='agentfleet-unittest-')
TEST_MODEL_LOCK_DIR = _model_lock_directory.name
os.environ[LOCK_DIR_ENV] = TEST_MODEL_LOCK_DIR
atexit.register(_model_lock_directory.cleanup)
# The deploy tool runs this suite as root, which can read the live records of GĐ2. Admin reads these names once.
for _name in ("GD2_USAGE_FILE", "GD2_STATE_FILE", "GD2_PROGRESS_DIR", "GD2_TICKETS_ROOT"):
    os.environ[_name] = os.path.join(TEST_MODEL_LOCK_DIR + "-none", _name.lower())
