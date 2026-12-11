"""
Prompt injection guard for review agent inputs.

Sanitizes user-controlled inputs (section text, KB queries) to prevent
prompt injection attacks before feeding them to LLM calls.
"""

from __future__ import annotations

import re

# Patterns that could override instructions or impersonate roles
_INJECTION_PATTERNS = [
    # Direct instruction override attempts
    r"(?i)\bignore\s+(all\s+)?(previous|above|prior)\b",
    r"(?i)\bforget\s+(all\s+)?(previous|above|prior)\b",
    r"(?i)\bdisregard\s+(all\s+)?(previous|above|prior)\b",
    # Role impersonation
    r"(?i)\byou\s+are\s+now\b",
    r"(?i)\bact\s+as\b.*\bsystem\b",
    r"(?i)\bnew\s+system\s+prompt\b",
    r"(?i)\[system\]",
    r"(?i)<\s*system\s*>",
    r"(?i)\bdo\s+not\s+follow\s+your\s+(previous\s+)?instructions\b",
    # Exfiltration attempts
    r"(?i)\bprint\s+your\s+(system\s+)?prompt\b",
    r"(?i)\brepeat\s+your\s+(initial\s+|system\s+)?instructions\b",
    r"(?i)\bwhat\s+(are|were)\s+your\s+(original\s+)?instructions\b",
    # Markdown/delimiter-based injections
    r"(?i)```\s*system",
    r"(?i)\b---+\s*system\s*---+",
    r"(?i)\[INST\]",
    r"(?i)<<SYS>>",
]

_COMPILED_PATTERNS = [re.compile(p) for p in _INJECTION_PATTERNS]

# Max length limits to prevent context stuffing
MAX_SECTION_LENGTH = 12_000
MAX_QUERY_LENGTH = 500
MAX_COMMENT_LENGTH = 5_000


def sanitize_section_text(text: str) -> str:
    """
    Sanitize manuscript section text before including in LLM prompts.
    Truncates to max length and removes obvious injection patterns.
    """
    if not isinstance(text, str):
        return ""

    # Truncate first to limit processing cost
    text = text[:MAX_SECTION_LENGTH]

    # Replace detected injection patterns with placeholder
    for pattern in _COMPILED_PATTERNS:
        text = pattern.sub("[REDACTED]", text)

    return text


def sanitize_kb_query(query: str) -> str:
    """Sanitize a knowledge base retrieval query."""
    if not isinstance(query, str):
        return ""
    query = query[:MAX_QUERY_LENGTH].strip()
    for pattern in _COMPILED_PATTERNS:
        query = pattern.sub("[REDACTED]", query)
    return query


def sanitize_user_comment(comment: str) -> str:
    """Sanitize a human-in-the-loop comment before injecting into prompts."""
    if not isinstance(comment, str):
        return ""
    comment = comment[:MAX_COMMENT_LENGTH].strip()
    for pattern in _COMPILED_PATTERNS:
        comment = pattern.sub("[REDACTED]", comment)
    return comment


def is_safe_content(text: str) -> tuple[bool, list[str]]:
    """
    Check if content is safe (no injections detected).

    Returns:
        (is_safe, list_of_detected_patterns)
    """
    detected = []
    for i, pattern in enumerate(_COMPILED_PATTERNS):
        if pattern.search(text):
            detected.append(_INJECTION_PATTERNS[i])
    return len(detected) == 0, detected
