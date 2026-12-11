"""
Prompt templates (SPEC-ai-gateway R6): text files `<id>/v<n>.txt` in this
folder, released by a line `<id> v<n> <sha256>` in `prompts.lock`.

A released version never changes: check_lock() (run by the test suite) fails
when a released file's hash no longer matches. To change a prompt, add the
next version's file and its lock line; the failure message prints the line.
A version without a lock line is not released and can't be used.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).parent
LOCK_FILE = "prompts.lock"
_VERSION_FILE = re.compile(r"^v([1-9][0-9]*)\.txt$")


@dataclass(frozen=True)
class Prompt:
    id: str
    version: int
    text: str


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _lock(root: Path) -> dict[tuple[str, int], str]:
    path = root / LOCK_FILE
    if not path.is_file():
        return {}
    entries = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        template_id, version, digest = line.split()
        entries[(template_id, int(version.removeprefix("v")))] = digest
    return entries


def _files(root: Path) -> dict[tuple[str, int], Path]:
    found = {}
    for folder in sorted(p for p in root.iterdir() if p.is_dir() and p.name[0] != "_"):
        for f in folder.iterdir():
            match = _VERSION_FILE.match(f.name)
            if match:
                found[(folder.name, int(match.group(1)))] = f
    return found


def check_lock(root: Path = ROOT) -> list[str]:
    """Every problem with the folder against its lock; empty when all is well."""
    lock, files = _lock(root), _files(root)
    problems = []
    for (template_id, version), digest in sorted(lock.items()):
        path = files.get((template_id, version))
        if path is None:
            problems.append(
                f"{template_id} v{version}: locked, but the file is missing"
            )
        elif _sha(path.read_bytes()) != digest:
            problems.append(
                f"{template_id} v{version}: changed since it was released."
                f" Restore it and add v{version + 1} instead"
            )
    for key in sorted(files.keys() - lock.keys()):
        template_id, version = key
        problems.append(
            f"{template_id} v{version}: not in {LOCK_FILE}. To release it, add the line:"
            f" {template_id} v{version} {_sha(files[key].read_bytes())}"
        )
    return problems


def find_released(text: str, root: Path = ROOT) -> Prompt | None:
    """The released template whose text this is, if any (for the old call sites)."""
    for template_id, version in sorted(_lock(root)):
        prompt = get_prompt(template_id, version, root)
        if prompt.text == text:
            return prompt
    return None


@lru_cache
def get_prompt(
    template_id: str, version: int | None = None, root: Path = ROOT
) -> Prompt:
    """A released version of a template; the latest released one by default."""
    lock = _lock(root)
    released = sorted(v for (t, v) in lock if t == template_id)
    if not released:
        raise LookupError(f"No released prompt template {template_id!r}")
    if version is None:
        version = released[-1]
    path = root / template_id / f"v{version}.txt"
    if version not in released:
        if path.is_file():
            raise LookupError(f"{template_id} v{version} is not released")
        raise LookupError(f"No prompt template {template_id} v{version}")
    data = path.read_bytes()
    if _sha(data) != lock[(template_id, version)]:
        raise LookupError(f"{template_id} v{version} doesn't match {LOCK_FILE}")
    return Prompt(template_id, version, data.decode("utf-8"))
