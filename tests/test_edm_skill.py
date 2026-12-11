# -*- coding: utf-8 -*-
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


SKILL_SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "skills"
    / "edm-download"
    / "scripts"
    / "edm_dl.py"
)


def _load_skill_script():
    spec = importlib.util.spec_from_file_location("edm_skill_script", SKILL_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_edm_skill_classifies_locked_target_file():
    mod = _load_skill_script()

    locked = mod.categorize_error(
        "[WinError 32] 另一个程序正在使用此文件，进程无法访问。"
    )
    assert locked["code"] == "file_locked"
    assert "path" in locked["suggestion"]


def test_edm_skill_reports_collision_renamed_output():
    mod = _load_skill_script()

    summary = mod._task_summary({
        "id": "task-1",
        "status": "completed",
        "filename": "opencode-desktop-win-x64 (1).exe",
        "downloaded": 10,
        "total_size": 10,
        "extra": {"renamed_on_collision": "opencode-desktop-win-x64 (1).exe"},
    })

    assert summary["renamed_on_collision"] is True


def test_edm_skill_resolves_completed_path_after_restart(tmp_path):
    mod = _load_skill_script()
    output = tmp_path / "model.onnx"
    output.write_bytes(b"model")

    summary = mod._task_summary({
        "status": "completed",
        "filename": "model.onnx",
        "save_path": str(tmp_path),
    })

    assert summary["path"] == str(output)


def test_edm_skill_falls_back_to_a_writable_state_dir(tmp_path):
    mod = _load_skill_script()
    blocked = tmp_path / "blocked"
    blocked.write_text("not a directory", encoding="utf-8")
    writable = tmp_path / "state"

    selected = mod._state_dir("", candidates=[blocked, writable])

    assert selected == writable
    assert writable.is_dir()


def test_edm_skill_uses_installed_home_anchor_from_any_cwd(tmp_path, monkeypatch):
    mod = _load_skill_script()
    skill = tmp_path / "skill"
    (skill / "scripts").mkdir(parents=True)
    home = tmp_path / "EDM"
    (home / "edm").mkdir(parents=True)
    (home / "edm" / "engine.py").write_text("", encoding="utf-8")
    (skill / "edm_home.txt").write_text(str(home), encoding="utf-8")
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.chdir(other)
    monkeypatch.delenv("EDM_HOME", raising=False)

    assert mod._resolve_edm_home(skill) == home.resolve()


def test_edm_skill_reports_missing_home_before_import(tmp_path):
    installed = tmp_path / "installed" / "edm-download"
    scripts = installed / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy2(SKILL_SCRIPT, scripts / "edm_dl.py")
    work = tmp_path / "work"
    work.mkdir()
    env = dict(os.environ)
    env.pop("EDM_HOME", None)
    env["EDM_SKILL_REEXEC"] = "1"

    result = subprocess.run(
        [sys.executable, str(scripts / "edm_dl.py"), "doctor"],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        timeout=20,
    )

    assert result.returncode == 1
    payload = json.loads(result.stdout.strip())
    assert payload["ok"] is False
    assert payload["error_category"] == "edm_home_missing"
    assert "sync_edm_skill.ps1" in payload["error"]
