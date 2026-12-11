"""
Only the gateway talks to AI providers (SPEC-ai-gateway R1, criterion 2):
no module outside app/ai_gateway/ imports a provider SDK or names a
provider's address. Reads the source with ast; imports nothing.
"""

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
GATEWAY = APP / "ai_gateway"

PROVIDER_SDKS = {"openai", "anthropic", "google.generativeai", "google.genai", "ollama"}
PROVIDER_ADDRESSES = (
    "api.openai.com",
    "openrouter.ai",
    "api.anthropic.com",
    "generativelanguage.googleapis.com",
    "openai.azure.com",
    "localhost:11434",
    "/api/generate",
    "/api/tags",
)


def _outside_gateway():
    for path in sorted(APP.rglob("*.py")):
        if GATEWAY not in path.parents:
            yield path


def _violations(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    found = []
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        for name in names:
            if any(name == sdk or name.startswith(sdk + ".") for sdk in PROVIDER_SDKS):
                found.append(f"line {node.lineno}: imports {name}")
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            for address in PROVIDER_ADDRESSES:
                if address in node.value:
                    found.append(f"line {node.lineno}: names {address!r}")
    return found


def test_no_provider_sdk_or_address_outside_the_gateway():
    problems = {
        str(path.relative_to(APP.parent)): v
        for path in _outside_gateway()
        if (v := _violations(path))
    }
    assert problems == {}


def test_the_check_catches_both_kinds(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_text(
        "import openai\nfrom anthropic import Anthropic\nURL = 'https://api.openai.com/v1'\n"
    )
    assert _violations(bad) == [
        "line 1: imports openai",
        "line 2: imports anthropic",
        "line 3: names 'api.openai.com'",
    ]


def test_the_gateway_itself_is_where_providers_live():
    assert any(_violations(p) for p in GATEWAY.rglob("*.py"))
