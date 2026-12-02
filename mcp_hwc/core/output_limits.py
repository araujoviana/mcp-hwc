"""Output size limits shared by every tool that returns variable-length data.

The default budget is ``DEFAULT_MAX_OUTPUT_CHARS`` characters (roughly 5k tokens). It can be
changed globally with ``MCP_HWC_MAX_OUTPUT_CHARS`` or per call with ``max_output_chars``.
There is deliberately no "unlimited" value: one runaway response can use more context than
the rest of the conversation, so callers raise the budget up to ``MAX_OUTPUT_CHARS_CEILING``.
"""

from __future__ import annotations

import os
from typing import Annotated

from pydantic import Field

DEFAULT_MAX_OUTPUT_CHARS = 20_000
MAX_OUTPUT_CHARS_CEILING = 1_000_000
MAX_OUTPUT_CHARS_ENV = "MCP_HWC_MAX_OUTPUT_CHARS"

_HEAD_SHARE = 0.25

MaxOutputChars = Annotated[
    int | None,
    Field(
        description=(
            f"Output budget in chars (default {DEFAULT_MAX_OUTPUT_CHARS}, "
            f"max {MAX_OUTPUT_CHARS_CEILING}). Longer output is cut in the middle."
        ),
        ge=1,
    ),
]


def resolve_max_output_chars(value: int | None = None) -> int:
    """Return the effective output budget: explicit value, then env var, then default."""
    if value is None:
        raw = (os.getenv(MAX_OUTPUT_CHARS_ENV) or "").strip()
        if not raw:
            return DEFAULT_MAX_OUTPUT_CHARS
        try:
            value = int(raw)
        except ValueError as exc:
            raise ValueError(f"{MAX_OUTPUT_CHARS_ENV} must be an integer, got {raw!r}") from exc
    if value < 1:
        raise ValueError("max_output_chars must be at least 1")
    return min(value, MAX_OUTPUT_CHARS_CEILING)


def truncate_text(text: str | None, max_chars: int | None = None) -> str | None:
    """Cut the middle of ``text`` when it exceeds the budget, keeping the head and the tail.

    Errors and final results usually sit at the end of command output and logs, so the
    tail gets most of the budget. The marker says how much was removed and how to raise it.
    """
    if text is None:
        return None
    limit = resolve_max_output_chars(max_chars)
    if len(text) <= limit:
        return text
    head = int(limit * _HEAD_SHARE)
    tail = limit - head
    omitted = len(text) - head - tail
    marker = (
        f"\n... [{omitted} of {len(text)} chars omitted; "
        f"pass max_output_chars (max {MAX_OUTPUT_CHARS_CEILING}) to see more] ...\n"
    )
    return text[:head] + marker + text[len(text) - tail :]
