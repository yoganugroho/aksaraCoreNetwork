"""Recorded answers for the fake provider, shared by the AI test files."""

from pathlib import Path

AGENT_TEMPLATES = (
    "review.scope_agent",
    "review.methodology_agent",
    "review.writing_agent",
    "review.compliance_agent",
    "review.domain_expert_agent",
    "review.meta_reviewer_agent",
)


def record(root: Path, answer: str, *templates: str) -> None:
    """Every named template answers `answer`; by default the six review agents."""
    for template in templates or AGENT_TEMPLATES:
        (root / template).mkdir(exist_ok=True)
        (root / template / "default.txt").write_text(answer)
