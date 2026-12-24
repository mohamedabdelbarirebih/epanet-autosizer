"""The tests must not write in the real settings folder of the user."""

import os
import tempfile

os.environ["APPDATA"] = tempfile.mkdtemp(prefix="autosizer_tests_")
