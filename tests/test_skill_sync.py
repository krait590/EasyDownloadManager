import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
SYNC_SCRIPT = REPO_ROOT / "scripts" / "sync_edm_skill.ps1"
SKILL_DIR = REPO_ROOT / "skills" / "edm-download"


@pytest.mark.skipif(os.name != "nt", reason="Windows agent skill roots use junctions")
def test_sync_installs_skill_into_all_agent_roots(tmp_path):
    powershell = shutil.which("powershell")
    assert powershell, "Windows PowerShell is required"

    user_home = tmp_path / "home"
    for root in (".codex", ".claude", ".codebuddy", ".workbuddy"):
        (user_home / root).mkdir(parents=True)

    command = [
        powershell,
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(SYNC_SCRIPT),
        "-SourceDir",
        str(SKILL_DIR),
        "-UserHome",
        str(user_home),
    ]

    first = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
    assert first.returncode == 0, first.stderr
    status = json.loads(first.stdout.strip().splitlines()[-1])
    assert status["ok"] is True
    assert {entry["agent"] for entry in status["agents"]} == {
        "codex",
        "claude",
        "codebuddy",
        "workbuddy",
    }

    canonical_skill = user_home / ".agents" / "skills" / "edm-download" / "SKILL.md"
    expected = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert canonical_skill.read_text(encoding="utf-8") == expected

    for root in (".codex", ".claude", ".codebuddy", ".workbuddy"):
        installed = user_home / root / "skills" / "edm-download" / "SKILL.md"
        assert installed.read_text(encoding="utf-8") == expected

    second = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
    assert second.returncode == 0, second.stderr
