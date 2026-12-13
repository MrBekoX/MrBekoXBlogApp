"""Mask identifiers before audit, trace export, or dashboard text.

User-visible answers are not rewritten here. Output DLP is a separate gate.
The masks are operational redaction, not a claim about a legal retention class.
"""

from __future__ import annotations

import re

__all__ = ["mask_pii"]

_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_PHONE = re.compile(r"(?<!\w)(?:\+?\d[\d\s().-]{8,}\d)")
_SECRET = re.compile(
    r"(?i)\b(?:sk-[A-Za-z0-9_-]{8,}|sk-proj-[A-Za-z0-9_-]{8,}|AKIA[0-9A-Z]{16}|"
    r"Bearer\s+[A-Za-z0-9._~+/-]{8,}|postgres(?:ql)?://[^\s\"']+:[^\s\"']+@)"
)
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{8,}\b")
_TC = re.compile(r"(?<!\d)\d{11}(?!\d)")


def mask_pii(text: str) -> str:
    """Replace emails, phone numbers, national-id shaped numbers, and secrets."""

    masked = _SECRET.sub("[secret]", text)
    masked = _JWT.sub("[token]", masked)
    masked = _EMAIL.sub("[email]", masked)
    masked = _PHONE.sub("[phone]", masked)
    return _TC.sub("[id]", masked)
