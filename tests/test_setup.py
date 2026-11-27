import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(("collector", "args", "error"), [
    ("rest", ["--backfill-start", "2026-01-01"], "ordered past UTC timestamps"),
    ("websocket", ["--cadence", "5"], "invalid choice"),
])
def test_collector_cli_docs_and_configuration(collector, args, error, tmp_path):
    command = [sys.executable, "-m", "api", collector]
    help_result = subprocess.run([*command, "--help"], cwd=ROOT, capture_output=True, text=True, check=True)
    assert "--data-dir" in help_result.stdout
    destination = tmp_path / "custom"
    result = subprocess.run([*command, "--data-dir", str(destination), *args],
                            cwd=ROOT, capture_output=True, text=True, check=False)
    assert result.returncode == 2
    assert error in result.stderr
    assert not destination.exists()
