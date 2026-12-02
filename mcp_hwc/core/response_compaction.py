"""Shrink SDK call results at the MCP tool boundary.

Applied only where results are handed to the model. Internal workflows call
`HuaweiCloudSdkService.call_operation` directly and need the full result
(pagination, `.get("servers")`), so nothing here may run inside that method.
"""

from __future__ import annotations

import json
from typing import Any

from mcp_hwc.core.output_limits import MAX_OUTPUT_CHARS_CEILING, resolve_max_output_chars

DEFAULT_MAX_ITEMS = 20

_VERBOSE_ONLY_KEYS = frozenset(
    {
        "display_name",
        "implementation",
        "sdk_package_root",
        "api_version",
        "available_api_versions",
        "credential_scope",
        "endpoint",
    }
)

_TRUNCATION_HINT = (
    "Lists were cut to fit max_items / max_output_chars, so more items exist than are shown. "
    "Select only the keys you need with `fields`, add filters or pagination in `parameters`, "
    f"or raise max_output_chars (max {MAX_OUTPUT_CHARS_CEILING})."
)


def _is_empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def compact_response(
    value: Any, max_items: int = DEFAULT_MAX_ITEMS, *, strip_empty: bool = True
) -> tuple[Any, list[dict[str, object]]]:
    """Strip null/empty values and cap lists. `max_items=0` disables the cap.

    Pass ``strip_empty=False`` where an empty value is meaningful (Kubernetes manifests, for
    example, where ``emptyDir: {}`` is a real setting).
    """
    if max_items < 0:
        raise ValueError("max_items must be >= 0")
    truncations: list[dict[str, object]] = []
    return _compact(value, max_items, "", truncations, strip_empty), truncations


def _compact(
    value: Any,
    max_items: int,
    path: str,
    truncations: list[dict[str, object]],
    strip_empty: bool = True,
) -> Any:
    if isinstance(value, dict):
        compacted: dict[str, Any] = {}
        for key, item in value.items():
            child_path = f"{path}.{key}" if path else str(key)
            child = _compact(item, max_items, child_path, truncations, strip_empty)
            if not (strip_empty and _is_empty(child)):
                compacted[key] = child
        return compacted
    if isinstance(value, list):
        shown = value
        if max_items and len(value) > max_items:
            shown = value[:max_items]
            truncations.append({"path": path or "$", "total": len(value), "shown": max_items})
        return [_compact(item, max_items, f"{path}[]", truncations, strip_empty) for item in shown]
    return value


def _largest_list(value: Any) -> int:
    if isinstance(value, dict):
        return max((_largest_list(item) for item in value.values()), default=0)
    if isinstance(value, list):
        return max([len(value), *(_largest_list(item) for item in value)])
    return 0


def _size(value: Any) -> int:
    return len(json.dumps(value, separators=(",", ":"), default=str))


def compact_to_budget(
    value: Any,
    max_items: int = DEFAULT_MAX_ITEMS,
    max_chars: int | None = None,
    *,
    strip_empty: bool = True,
) -> tuple[Any, list[dict[str, object]]]:
    """Compact ``value``, then halve the list cap until it fits the character budget.

    Structured data cannot be cut mid-string without breaking it, so the budget is met by
    showing fewer list items, as many as fit. ``max_items=0`` still means "no item cap", but
    the budget always applies.
    """
    limit = resolve_max_output_chars(max_chars)
    compacted, truncations = compact_response(value, max_items, strip_empty=strip_empty)
    if _size(compacted) <= limit:
        return compacted, truncations

    # Size only grows with the cap, so binary-search the largest cap that still fits.
    high = max_items or _largest_list(compacted)
    low = 1
    best = compact_response(value, low, strip_empty=strip_empty)
    while low < high - 1:
        mid = (low + high) // 2
        candidate = compact_response(value, mid, strip_empty=strip_empty)
        if _size(candidate[0]) <= limit:
            low, best = mid, candidate
        else:
            high = mid
    return best


def slim_call_result(
    result: Any,
    *,
    verbose: bool = False,
    max_items: int = DEFAULT_MAX_ITEMS,
    max_chars: int | None = None,
) -> Any:
    """Drop envelope metadata and compact `response`. `verbose=True` returns it untouched."""
    if verbose or not isinstance(result, dict):
        return result
    slim = {key: value for key, value in result.items() if key not in _VERBOSE_ONLY_KEYS}
    if "response" in slim:
        response, truncations = compact_to_budget(slim["response"], max_items, max_chars)
        slim["response"] = response
        if truncations:
            slim["truncated"] = {"lists": truncations, "hint": _TRUNCATION_HINT}
    return slim
