"""Redact personal data from log lines and event messages."""
from __future__ import annotations

import logging
import re

_PATTERNS = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
    (re.compile(r"(?i)(api[_-]?key|token|password|secret)\s*[=:]\s*\S+"), r"\1=[redacted]"),
    (re.compile(r"sk-[A-Za-z0-9_-]{16,}"), "[api-key]"),
]


_PHONE = re.compile(r"(?<![\w-])\+?\d[\d\s-]{8,}\d(?![\w-])")


def _phone(m: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", m.group(0))
    return "[phone]" if len(digits) >= 10 and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", m.group(0)) else m.group(0)


def redact(text: str) -> str:
    if not text:
        return text
    text = _PHONE.sub(_phone, text)
    for rx, rep in _PATTERNS:
        text = rx.sub(rep, text)
    return text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # pragma: no cover
            return True
        record.msg, record.args = redact(msg), ()
        return True


def install_log_redaction(level: str = "INFO") -> None:
    logging.basicConfig(level=getattr(logging, level.upper(), logging.INFO),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    f = RedactingFilter()
    for h in logging.getLogger().handlers:
        h.addFilter(f)
