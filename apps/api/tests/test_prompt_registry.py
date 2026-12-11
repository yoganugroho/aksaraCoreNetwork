"""
Prompt template registry and lock (SPEC-ai-gateway R6; task G3). No DB.
"""

import hashlib

import pytest

from app.ai_gateway import prompts
from app.ai_gateway.prompts import Prompt, check_lock, get_prompt

# SHA-256 of each prompt string as it was in the code before it moved to a
# file (ai_tasks.py and review_agents/agents.py, 2026-11-12). Version 1 must
# be byte-identical to it.
BEFORE = {
    "review.system": "933ece9593077c6aab079b211a0f7b3f271ea6f99f083d97b65946966471541c",
    "metadata.system": "e1391f81ff164b801fe30cf6e80c2a1ae48e1d5e0ea1d799a01c55730597af8a",
    "review.scope_agent": "d8e1a4591cbd2c01eee9d79a59a50f3c5c503ab40b979222cca0c6e484a8bec4",
    "review.methodology_agent": "6351f7b04593e82bea68568c91517bd23bcc435ed3982cbbb81e706e88c9a70c",
    "review.writing_agent": "533f77a2c6d1e6c69906e78e49fdfd57a1c23748cb7c59e5b0c873d229f13ba9",
    "review.compliance_agent": "5314146efaa219515a9b43abf9524e276c8deabb376c8702bc0b6535cdc3d4df",
    "review.domain_expert_agent": "86bba4bb559adb3047f78acb821b79a8b46e9895e7bd28961848f0a7bc94e9d0",
    "review.meta_reviewer_agent": "125b0650e14fa5c73c1fb65e03e81705a104f1e90dc18c61e460267454daee5c",
}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.mark.parametrize("template_id", sorted(BEFORE))
def test_version_1_is_the_string_used_before(template_id):
    p = get_prompt(template_id, 1)
    assert p == Prompt(template_id, 1, p.text)
    assert _sha(p.text) == BEFORE[template_id]


def test_the_code_reads_the_registered_text():
    from app.services.review_agents import agents
    from app.workers import ai_tasks

    assert ai_tasks.REVIEW_SYSTEM_PROMPT == get_prompt("review.system").text
    # Personal mode stays on v1; journal drafts use v2 (SPEC-submissions, task S8).
    assert ai_tasks.METADATA_SYSTEM_PROMPT == get_prompt("metadata.system", 1).text
    assert ai_tasks.JOURNAL_METADATA_PROMPT == get_prompt("metadata.system", 2).text
    for cls in (
        agents.ScopeAgent,
        agents.MethodologyAgent,
        agents.WritingAgent,
        agents.ComplianceAgent,
        agents.DomainExpertAgent,
        agents.MetaReviewerAgent,
    ):
        name = cls.name.fget(None)
        assert cls.system_prompt.fget(None) == get_prompt(f"review.{name}").text


def test_the_repository_lock_matches():
    assert check_lock() == []


def test_latest_version_and_unknown_ids():
    assert get_prompt("review.system").version == 1
    with pytest.raises(LookupError, match="no.such"):
        get_prompt("no.such")
    with pytest.raises(LookupError, match="v9"):
        get_prompt("review.system", 9)


# ── The lock, on a copy of the folder ─────────────────────────────────────


@pytest.fixture
def root(tmp_path):
    (tmp_path / "demo").mkdir()
    (tmp_path / "demo" / "v1.txt").write_bytes(b"Hello, {name}.")
    (tmp_path / prompts.LOCK_FILE).write_text(f"demo v1 {_sha('Hello, {name}.')}\n")
    return tmp_path


def test_a_clean_copy_passes(root):
    assert check_lock(root) == []
    assert get_prompt("demo", root=root).text == "Hello, {name}."


def test_changing_a_released_file_fails(root):
    (root / "demo" / "v1.txt").write_bytes(b"Hello, {name}!")
    (problem,) = check_lock(root)
    assert "demo v1" in problem and "changed" in problem


def test_adding_v2_with_its_lock_line_passes(root):
    (root / "demo" / "v2.txt").write_bytes(b"Hi, {name}.")
    (problem,) = check_lock(root)
    # The failure says which line to add.
    assert f"demo v2 {_sha('Hi, {name}.')}" in problem
    with open(root / prompts.LOCK_FILE, "a") as lock:
        lock.write(f"demo v2 {_sha('Hi, {name}.')}\n")
    assert check_lock(root) == []
    assert get_prompt("demo", root=root) == Prompt("demo", 2, "Hi, {name}.")
    assert get_prompt("demo", 1, root=root).text == "Hello, {name}."


def test_a_locked_version_without_its_file_fails(root):
    (root / "demo" / "v1.txt").unlink()
    (problem,) = check_lock(root)
    assert "demo v1" in problem and "missing" in problem


def test_an_unlocked_version_cannot_be_used(root):
    (root / "demo" / "v2.txt").write_bytes(b"draft")
    assert get_prompt("demo", root=root).version == 1
    with pytest.raises(LookupError, match="not released"):
        get_prompt("demo", 2, root=root)
