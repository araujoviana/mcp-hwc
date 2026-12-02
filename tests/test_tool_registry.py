"""Unit tests for mcp_hwc.core.tool_registry."""

from __future__ import annotations

import copy

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from mcp_hwc.core.tool_registry import (
    ALL_TOOLSETS,
    DEFAULT_TOOLSETS,
    RegisteredTool,
    ToolRegistry,
    parse_read_only_flag,
    parse_toolsets,
    strip_redundant_schema_titles,
)


@pytest.mark.parametrize("raw", ["1", " 1 ", "true", "TRUE", "t", "\tt\n"])
def test_parse_read_only_flag_truthy(raw: str) -> None:
    assert parse_read_only_flag(raw) is True


@pytest.mark.parametrize(
    "raw",
    [None, "", "   ", "0", "false", "FALSE", "True", "T", "yes", "on", "y"],
)
def test_parse_read_only_flag_falsy(raw: str | None) -> None:
    assert parse_read_only_flag(raw) is False


def test_parse_toolsets_unset_or_empty_enables_everything() -> None:
    expected = set(ALL_TOOLSETS)
    assert parse_toolsets(None) == expected
    assert parse_toolsets("") == expected
    assert parse_toolsets("   ") == expected
    assert parse_toolsets(" , , ") == expected


def test_parse_toolsets_default_alias_is_slim_core() -> None:
    assert parse_toolsets("default") == set(DEFAULT_TOOLSETS)
    assert set(DEFAULT_TOOLSETS) < set(ALL_TOOLSETS)


def test_parse_toolsets_all_and_star() -> None:
    expected = set(ALL_TOOLSETS)
    assert parse_toolsets("all") == expected
    assert parse_toolsets("*") == expected
    assert parse_toolsets(" ALL ") == expected


def test_parse_toolsets_combinations_and_normalization() -> None:
    assert parse_toolsets("default,kubernetes") == set(DEFAULT_TOOLSETS) | {"kubernetes"}
    assert parse_toolsets(" DEFAULT , Kubernetes , ") == set(DEFAULT_TOOLSETS) | {"kubernetes"}
    assert parse_toolsets("compute, ssh") == {"compute", "ssh"}


def test_parse_toolsets_unknown_raises_value_error() -> None:
    with pytest.raises(ValueError) as exc_info:
        parse_toolsets("compute,not_a_toolset")

    message = str(exc_info.value)
    assert "not_a_toolset" in message
    for toolset in ALL_TOOLSETS:
        assert toolset in message


def test_strip_redundant_schema_titles_preserves_title_property_and_constraints() -> None:
    original = {
        "title": "CreateDocArguments",
        "type": "object",
        "required": ["title", "count"],
        "properties": {
            "title": {
                "title": "Title",
                "type": "string",
                "description": "Document title",
                "minLength": 1,
                "maxLength": 120,
                "pattern": "^[A-Za-z0-9 _-]+$",
            },
            "count": {
                "title": "Count",
                "type": "integer",
                "minimum": 1,
                "maximum": 100,
                "default": 5,
            },
            "mode": {
                "title": "Mode",
                "description": "Execution mode",
                "anyOf": [
                    {"title": "ModeValues", "type": "string", "enum": ["fast", "safe"]},
                    {"type": "null"},
                ],
                "default": None,
            },
            "tags": {
                "title": "Tags",
                "type": "array",
                "items": {
                    "title": "TagItem",
                    "type": "string",
                    "minLength": 2,
                },
            },
            "meta": {
                "title": "Meta",
                "type": "object",
                "default": {"title": "KeepLiteralDefaultTitle"},
                "additionalProperties": {"title": "MetaVal", "type": "string"},
            },
            "nested": {"$ref": "#/$defs/NestedModel"},
        },
        "$defs": {
            "NestedModel": {
                "title": "NestedModel",
                "type": "object",
                "required": ["title"],
                "properties": {
                    "title": {
                        "title": "Title",
                        "type": "string",
                        "description": "Nested title field",
                    }
                },
            }
        },
    }
    snapshot = copy.deepcopy(original)

    stripped = strip_redundant_schema_titles(original)

    # Input dict must not be mutated.
    assert original == snapshot

    assert "title" not in stripped
    assert stripped["required"] == ["title", "count"]

    # Literal field named "title" is preserved, while its metadata "title" is stripped.
    assert "title" in stripped["properties"]
    assert stripped["properties"]["title"] == {
        "type": "string",
        "description": "Document title",
        "minLength": 1,
        "maxLength": 120,
        "pattern": "^[A-Za-z0-9 _-]+$",
    }

    assert stripped["properties"]["count"] == {
        "type": "integer",
        "minimum": 1,
        "maximum": 100,
        "default": 5,
    }
    assert stripped["properties"]["mode"] == {
        "description": "Execution mode",
        "anyOf": [
            {"type": "string", "enum": ["fast", "safe"]},
            {"type": "null"},
        ],
        "default": None,
    }
    assert stripped["properties"]["tags"] == {
        "type": "array",
        "items": {"type": "string", "minLength": 2},
    }
    assert stripped["properties"]["meta"] == {
        "type": "object",
        "default": {"title": "KeepLiteralDefaultTitle"},
        "additionalProperties": {"type": "string"},
    }
    assert stripped["$defs"]["NestedModel"] == {
        "type": "object",
        "required": ["title"],
        "properties": {
            "title": {
                "type": "string",
                "description": "Nested title field",
            }
        },
    }


def test_registered_tool_infers_and_validates_read_only() -> None:
    def dummy() -> str:
        return "ok"

    inferred = RegisteredTool(
        name="list_items",
        toolset="compute",
        fn=dummy,
        annotations=ToolAnnotations(readOnlyHint=True),
    )
    assert inferred.read_only is True

    with pytest.raises(ValueError, match="readOnlyHint=False"):
        RegisteredTool(
            name="bad_tool",
            toolset="compute",
            fn=dummy,
            annotations=ToolAnnotations(readOnlyHint=False),
            read_only=True,
        )


def test_tool_registry_rejects_duplicates_and_unknown_toolsets() -> None:
    registry = ToolRegistry()

    def fn_a() -> str:
        return "a"

    def fn_b() -> str:
        return "b"

    registry.register(RegisteredTool(name="dup_tool", toolset="account", fn=fn_a))
    with pytest.raises(ValueError, match="Duplicate"):
        registry.register(RegisteredTool(name="dup_tool", toolset="compute", fn=fn_b))

    with pytest.raises(ValueError, match="Unknown toolset"):
        registry.register(RegisteredTool(name="bad_tool", toolset="nonexistent", fn=fn_a))

    with pytest.raises(ValueError, match="readOnlyHint=True"):
        registry.tool(
            "compute",
            read_only=False,
            annotations=ToolAnnotations(readOnlyHint=True),
        )(fn_b)


def test_tool_registry_resolve_deterministic_order_and_filtering() -> None:
    registry = ToolRegistry()

    @registry.tool("ssh", name="ssh_exec", read_only=False)
    def ssh_exec() -> str:
        return "exec"

    @registry.tool("compute", name="ecs_list_vms", annotations=ToolAnnotations(readOnlyHint=True))
    def ecs_list_vms() -> str:
        return "list"

    @registry.tool("compute", name="ecs_create_vm", read_only=False)
    def ecs_create_vm() -> str:
        return "create"

    @registry.tool("account", name="huaweicloud_whoami", read_only=True)
    def whoami() -> str:
        return "me"

    @registry.tool("compute", name="ecs_describe_vm", read_only=True)
    def ecs_describe_vm() -> str:
        return "describe"

    # Ordered by (index in ALL_TOOLSETS, tool.name), regardless of registration order.
    resolved_all = registry.resolve(set(ALL_TOOLSETS))
    assert [t.name for t in resolved_all] == [
        "huaweicloud_whoami",
        "ecs_create_vm",
        "ecs_describe_vm",
        "ecs_list_vms",
        "ssh_exec",
    ]

    # Filtered to selected toolsets.
    resolved_compute = registry.resolve({"compute"})
    assert [t.name for t in resolved_compute] == [
        "ecs_create_vm",
        "ecs_describe_vm",
        "ecs_list_vms",
    ]

    # read_only=True overrides toolset selection and excludes write tools even in enabled toolsets.
    resolved_ro = registry.resolve(set(ALL_TOOLSETS), read_only=True)
    assert [t.name for t in resolved_ro] == [
        "huaweicloud_whoami",
        "ecs_describe_vm",
        "ecs_list_vms",
    ]


@pytest.mark.anyio
async def test_tool_registry_apply_to_fastmcp() -> None:
    registry = ToolRegistry()

    @registry.tool(
        "compute",
        name="ecs_list",
        title="List ECS",
        description="List VMs",
        annotations=ToolAnnotations(readOnlyHint=True),
    )
    def ecs_list(region: str = "la-south-2") -> dict[str, str]:
        return {"region": region}

    @registry.tool(
        "compute",
        name="ecs_delete",
        title="Delete ECS",
        description="Delete VM",
        annotations=ToolAnnotations(destructiveHint=True),
        read_only=False,
    )
    def ecs_delete(vm_id: str) -> dict[str, str]:
        return {"deleted": vm_id}

    @registry.tool(
        "account",
        name="account_info",
        annotations=ToolAnnotations(readOnlyHint=True),
    )
    def account_info() -> str:
        """Return account info."""
        return "ok"

    mcp_full = MCPServer("test-full")
    applied_full = registry.apply_to(mcp_full, enabled_toolsets={"account", "compute"})
    assert [t.name for t in applied_full] == ["account_info", "ecs_delete", "ecs_list"]

    listed_full = await mcp_full.list_tools()
    assert [t.name for t in listed_full] == ["account_info", "ecs_delete", "ecs_list"]
    by_name = {t.name: t for t in listed_full}
    assert by_name["ecs_list"].title == "List ECS"
    assert by_name["ecs_list"].description == "List VMs"
    assert by_name["ecs_list"].annotations is not None
    assert by_name["ecs_list"].annotations.read_only_hint is True
    assert by_name["account_info"].description == "Return account info."

    mcp_ro = MCPServer("test-ro")
    applied_ro = registry.apply_to(
        mcp_ro,
        enabled_toolsets={"account", "compute"},
        read_only=True,
    )
    assert [t.name for t in applied_ro] == ["account_info", "ecs_list"]
    listed_ro = await mcp_ro.list_tools()
    assert [t.name for t in listed_ro] == ["account_info", "ecs_list"]
