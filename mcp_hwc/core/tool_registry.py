"""Tool registry, toolset parsing, read-only filtering, and schema normalization."""

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from mcp.types import ToolAnnotations

# The slim "core" catalog. Selected explicitly with ``MCP_HWC_TOOLSETS=default``;
# an unset/empty spec now exposes every toolset (see ``parse_toolsets``).
DEFAULT_TOOLSETS: tuple[str, ...] = (
    "account",
    "api",
    "compute",
    "storage",
    "observability",
)

ALL_TOOLSETS: tuple[str, ...] = (
    "account",
    "api",
    "compute",
    "storage",
    "observability",
    "kubernetes",
    "containers",
    "serverless",
    "bigdata",
    "pricing",
    "sfs",
    "ssh",
)

_READ_ONLY_TRUTHY_VALUES = frozenset({"1", "true", "TRUE", "t"})

_SCHEMA_MAPPING_KEYS = frozenset(
    {
        "properties",
        "patternProperties",
        "$defs",
        "definitions",
        "dependentSchemas",
        "dependencies",
    }
)
_SCHEMA_SUBSCHEMA_KEYS = frozenset(
    {
        "items",
        "additionalProperties",
        "contains",
        "not",
        "if",
        "then",
        "else",
        "propertyNames",
        "unevaluatedProperties",
        "unevaluatedItems",
    }
)
_SCHEMA_LIST_KEYS = frozenset({"allOf", "anyOf", "oneOf", "prefixItems"})


def parse_read_only_flag(raw: str | None) -> bool:
    """Return True only for strict GitHub MCP Server read-only truthy values."""
    return (raw or "").strip() in _READ_ONLY_TRUTHY_VALUES


def parse_toolsets(
    raw: str | None,
    *,
    default_toolsets: tuple[str, ...] = DEFAULT_TOOLSETS,
    all_toolsets: tuple[str, ...] = ALL_TOOLSETS,
) -> set[str]:
    """Parse a comma-separated toolset specification into a validated set of names.

    An unset or empty specification enables every toolset. ``default`` selects only
    the slim core catalog, and ``all`` / ``*`` select every toolset explicitly.
    """
    if raw is None or not raw.strip():
        return set(all_toolsets)

    tokens = [part.strip().lower() for part in raw.split(",") if part.strip()]
    if not tokens:
        return set(all_toolsets)

    valid_toolsets = set(all_toolsets)
    resolved: set[str] = set()
    unknown: list[str] = []

    for token in tokens:
        if token == "default":
            resolved.update(default_toolsets)
        elif token in {"all", "*"}:
            resolved.update(all_toolsets)
        elif token in valid_toolsets:
            resolved.add(token)
        else:
            unknown.append(token)

    if unknown:
        valid_list = ", ".join(all_toolsets)
        unknown_list = ", ".join(unknown)
        raise ValueError(
            f"Unknown toolset(s): {unknown_list}. "
            f"Valid toolsets are: {valid_list} (or aliases: default, all, *)."
        )

    return resolved


def _strip_schema_node(node: dict[str, Any]) -> dict[str, Any]:
    """Recursively strip metadata 'title' strings from a JSON Schema node."""
    cleaned: dict[str, Any] = {}
    for key, value in node.items():
        if key == "title" and isinstance(value, str):
            continue
        if key in _SCHEMA_MAPPING_KEYS and isinstance(value, dict):
            cleaned[key] = {
                entry_key: (
                    _strip_schema_node(entry_value)
                    if isinstance(entry_value, dict)
                    else copy.deepcopy(entry_value)
                )
                for entry_key, entry_value in value.items()
            }
        elif key in _SCHEMA_SUBSCHEMA_KEYS:
            if isinstance(value, dict):
                cleaned[key] = _strip_schema_node(value)
            elif isinstance(value, list):
                cleaned[key] = [
                    _strip_schema_node(item) if isinstance(item, dict) else copy.deepcopy(item)
                    for item in value
                ]
            else:
                cleaned[key] = copy.deepcopy(value)
        elif key in _SCHEMA_LIST_KEYS and isinstance(value, list):
            cleaned[key] = [
                _strip_schema_node(item) if isinstance(item, dict) else copy.deepcopy(item)
                for item in value
            ]
        else:
            cleaned[key] = copy.deepcopy(value)
    return cleaned


def strip_redundant_schema_titles(schema: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a JSON Schema dict with redundant metadata 'title' keys removed."""
    return _strip_schema_node(schema)


@dataclass(frozen=True)
class RegisteredTool:
    """Metadata and callable for a tool managed by ToolRegistry."""

    name: str
    toolset: str
    fn: Callable[..., Any]
    title: str | None = None
    description: str | None = None
    annotations: ToolAnnotations | None = None
    read_only: bool = False

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise ValueError("Tool name must be a non-empty string.")
        if self.annotations is not None and self.annotations.read_only_hint is not None:
            if self.read_only and self.annotations.read_only_hint is False:
                raise ValueError(
                    f"Tool {self.name!r} sets read_only=True but annotations.readOnlyHint=False."
                )
            if not self.read_only and self.annotations.read_only_hint is True:
                object.__setattr__(self, "read_only", True)


class ToolRegistry:
    """Central registry for filtering, ordering, and binding MCP tools by toolset."""

    def __init__(self, *, all_toolsets: tuple[str, ...] = ALL_TOOLSETS) -> None:
        self._all_toolsets = all_toolsets
        self._toolset_order = {name: idx for idx, name in enumerate(all_toolsets)}
        self._tools: dict[str, RegisteredTool] = {}

    def register(self, tool: RegisteredTool) -> None:
        """Register a tool after validating its toolset and uniqueness."""
        if tool.toolset not in self._toolset_order:
            valid_list = ", ".join(self._all_toolsets)
            raise ValueError(
                f"Unknown toolset {tool.toolset!r} for tool {tool.name!r}. "
                f"Valid toolsets: {valid_list}."
            )
        if tool.name in self._tools:
            raise ValueError(f"Duplicate tool name {tool.name!r} is already registered.")
        self._tools[tool.name] = tool

    def tool(
        self,
        toolset: str,
        *,
        name: str | None = None,
        title: str | None = None,
        description: str | None = None,
        annotations: ToolAnnotations | None = None,
        read_only: bool | None = None,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        """Decorator that registers a callable in this registry."""

        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            if read_only is False and annotations is not None and annotations.read_only_hint is True:
                raise ValueError(
                    f"Tool {(name or fn.__name__)!r} sets read_only=False "
                    "but annotations.readOnlyHint=True."
                )
            resolved_read_only = (
                bool(annotations is not None and annotations.read_only_hint is True)
                if read_only is None
                else read_only
            )
            registered = RegisteredTool(
                name=name or fn.__name__,
                toolset=toolset,
                fn=fn,
                title=title,
                description=description,
                annotations=annotations,
                read_only=resolved_read_only,
            )
            self.register(registered)
            return fn

        return decorator

    def resolve(
        self,
        enabled_toolsets: set[str],
        *,
        read_only: bool = False,
    ) -> list[RegisteredTool]:
        """Return enabled tools sorted deterministically by (toolset_index, tool.name)."""
        filtered = [
            tool
            for tool in self._tools.values()
            if tool.toolset in enabled_toolsets and (not read_only or tool.read_only is True)
        ]
        return sorted(
            filtered,
            key=lambda tool: (self._toolset_order[tool.toolset], tool.name),
        )

    def apply_to(
        self,
        mcp: Any,
        *,
        enabled_toolsets: set[str],
        read_only: bool = False,
    ) -> list[RegisteredTool]:
        """Bind resolved tools onto an MCPServer-compatible server in deterministic order."""
        resolved = self.resolve(enabled_toolsets, read_only=read_only)
        for tool in resolved:
            kwargs: dict[str, Any] = {"name": tool.name}
            if tool.title is not None:
                kwargs["title"] = tool.title
            if tool.description is not None:
                kwargs["description"] = tool.description
            if tool.annotations is not None:
                kwargs["annotations"] = tool.annotations
            mcp.tool(**kwargs)(tool.fn)
            tool_manager = getattr(mcp, "_tool_manager", None)
            tools_map = getattr(tool_manager, "_tools", None)
            if isinstance(tools_map, dict) and tool.name in tools_map:
                registered = tools_map[tool.name]
                if isinstance(getattr(registered, "parameters", None), dict):
                    registered.parameters = strip_redundant_schema_titles(registered.parameters)
                if isinstance(getattr(registered, "output_schema", None), dict):
                    registered.output_schema = strip_redundant_schema_titles(
                        registered.output_schema
                    )
        return resolved
