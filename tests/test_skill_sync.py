import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
SYNC_SCRIPT = REPO_ROOT / "scripts" / "sync_edm_skill.ps1"
SKILL_DIR = REPO_ROOT / "skills" / "edm-download"


@pytest.mark.skipif(os.name != "nt", reason="Windows paths require PowerShell sync")
def test_sync_installs_skill_into_all_agent_roots(tmp_path):
    powershell = shutil.which("powershell")
    assert powershell, "Windows PowerShell is required"

    user_home = tmp_path / "home"
    codex_home = tmp_path / "codex-home"
    codex_home.mkdir(parents=True)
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
        "-CodexHome",
        str(codex_home),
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
    assert {entry["mode"] for entry in status["agents"]} == {"copy"}

    relative_files = (
        Path("SKILL.md"),
        Path("agents") / "openai.yaml",
        Path("evals") / "evals.json",
        Path("scripts") / "edm_dl.py",
    )
    expected = {
        relative: (SKILL_DIR / relative).read_bytes()
        for relative in relative_files
    }
    canonical_skill = user_home / ".agents" / "skills" / "edm-download"
    for relative in relative_files:
        assert (canonical_skill / relative).read_bytes() == expected[relative]

    installed_roots = (
        codex_home / "skills" / "edm-download",
        user_home / ".claude" / "skills" / "edm-download",
        user_home / ".codebuddy" / "skills" / "edm-download",
        user_home / ".workbuddy" / "skills" / "edm-download",
    )
    for installed_root in installed_roots:
        assert not (Path(installed_root).is_symlink()
                    or getattr(Path(installed_root), "is_junction", lambda: False)())
        for relative in relative_files:
            assert (installed_root / relative).read_bytes() == expected[relative]

    second = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
    assert second.returncode == 0, second.stderr
