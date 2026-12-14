import json
import re
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = REPO_ROOT / "skills" / "edm-download"


def _frontmatter() -> str:
    text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    return text.split("---", 2)[1]


def _description() -> str:
    match = re.search(r'(?m)^description:\s*"([^"]+)"\s*$', _frontmatter())
    assert match, "SKILL.md must expose a quoted single-line description"
    return match.group(1)


def test_skill_description_frontloads_download_and_size_triggers():
    description = _description()

    assert len(description) <= 220
    assert description.startswith("下载")
    for trigger in ("100 MiB", "104857600 bytes", "失败", "回退 EDM",
                    "HTTP(S)", "curl", "Hugging Face", "ModelScope"):
        assert trigger in description


def test_skill_allows_implicit_agent_invocation():
    interface = (SKILL_DIR / "agents" / "openai.yaml").read_text(encoding="utf-8")
    assert "allow_implicit_invocation: true" in interface
    assert "$edm-download" in interface


def test_skill_evals_cover_hundred_mib_and_failure_fallback_routing():
    payload = json.loads((SKILL_DIR / "evals" / "evals.json").read_text(encoding="utf-8"))
    combined = "\n".join(
        f"{item['prompt']}\n{item['expected_output']}"
        for item in payload["evals"]
    )
    assert "100 MiB" in combined
    assert "失败后自动回退 EDM" in combined
    assert "不要重复手写下载方案" in combined
