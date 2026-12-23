"""Evidence that the guard works in an app that installs only ``ai_policy``, inside the default run."""

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def assert_passes_without_billing(test_file):
    """Run ``test_file`` with only ``ai_policy`` installed; every test of it has to run and pass."""
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--ds=tests.settings_ai_policy_only", "-q", "-p", "no:cacheprovider",
         test_file],
        cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT)}, capture_output=True, text=True, timeout=600)
    output = result.stdout + result.stderr
    tail = "\n".join(output.strip().splitlines()[-30:])
    summary = next((line for line in reversed(output.strip().splitlines()) if re.search(r"\d+ (passed|failed|error)", line)), "")
    assert result.returncode == 0, tail
    assert re.search(r"\b[1-9]\d* passed\b", summary), tail
    assert not re.search(r"\b(skipped|failed|errors?|deselected)\b", summary), tail


def test_guard_suite_passes_without_the_billing_app_and_is_not_skipped():
    assert_passes_without_billing("tests/test_ai_guard_without_billing.py")
