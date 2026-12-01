from __future__ import annotations

import ast
import inspect
import textwrap
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Literal

READ_ONLY_PREFIXES: tuple[str, ...] = (
    "list_",
    "show_",
    "get_",
    "describe_",
    "check_",
    "count_",
    "query_",
    "search_",
    "head_",
    "stat_",
    "nova_list_",
    "nova_show_",
    "neutron_list_",
    "neutron_show_",
    "cinder_list_",
    "cinder_show_",
    "keystone_list_",
    "keystone_show_",
    "glance_list_",
    "glance_show_",
    "batch_list_",
    "batch_show_",
    "collect_",
    "estimate_",
    "preview_",
    "shows_",
)

MUTATING_TOKENS: tuple[str, ...] = (
    "delete",
    "reset",
    "set_",
    "create",
    "update",
    "change",
    "switch",
    "sync",
    "retry",
    "sign_",
    "consume",
    "subscribe",
    "unsubscribe",
    "confirm",
    "login",
    "import",
    "export",
    "migrate",
    "run_",
    "execute",
    "start",
    "stop",
    "restart",
    "reboot",
    "upgrade",
    "install",
    "attach",
    "detach",
    "bind",
    "unbind",
    "revoke",
    "purge",
    "terminate",
    "destroy",
    "remote_console",
)

READ_ONLY_POST_ALLOWLIST: frozenset[tuple[str, str, str]] = frozenset(
    {
        ("lts", "v2", "list_logs"),
        ("lts", "v2", "list_query_structured_logs"),
        ("bss", "v2", "list_rate_on_period_detail"),
        ("bss", "v2", "list_on_demand_resource_ratings"),
        ("bssintl", "v2", "list_rate_on_period_detail"),
        ("bssintl", "v2", "list_on_demand_resource_ratings"),
        ("ecs", "v2", "list_servers_by_tag"),
        ("vpc", "v2", "list_vpcs_by_tags"),
        ("vpc", "v2", "list_subnets_by_tags"),
        ("vpc", "v2", "list_security_groups_by_tags"),
        ("vpc", "v3", "count_firewalls_by_tags"),
        ("vpc", "v3", "count_ports_by_tags"),
        ("vpc", "v3", "count_sub_network_interfaces_by_tags"),
        ("evs", "v2", "list_volumes_by_tags"),
    }
)

DESTRUCTIVE_PREFIXES: tuple[str, ...] = (
    "delete_",
    "remove_",
    "batch_delete_",
    "purge_",
    "terminate_",
    "destroy_",
    "uninstall_",
    "revoke_",
    "nova_delete_",
    "neutron_delete_",
    "cinder_delete_",
    "keystone_delete_",
)


@dataclass(frozen=True)
class OperationClassification:
    """Static classification metadata for a Huawei Cloud SDK operation."""

    http_method: str
    access_level: Literal["read", "write", "destructive"]
    recommended_tool: Literal["api_read", "api_write"]


def _parse_helper_ast(helper: Any) -> ast.AST | None:
    if helper is None:
        return None
    try:
        source = textwrap.dedent(inspect.getsource(helper))
        return ast.parse(source)
    except (OSError, TypeError, IndentationError, SyntaxError):
        return None


def _extract_method_from_http_info_ast(tree: ast.AST) -> str | None:
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        for key, value in zip(node.keys, node.values, strict=True):
            if (
                isinstance(key, ast.Constant)
                and key.value == "method"
                and isinstance(value, ast.Constant)
                and isinstance(value.value, str)
            ):
                return value.value.upper()
    return None


def _extract_method_from_with_http_info_ast(tree: ast.AST) -> str | None:
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        for keyword in node.keywords:
            if (
                keyword.arg == "method"
                and isinstance(keyword.value, ast.Constant)
                and isinstance(keyword.value.value, str)
            ):
                return keyword.value.value.upper()
    return None


@lru_cache(maxsize=None)
def _extract_http_method_cached(client_class: type, operation: str) -> str | None:
    http_info_helper = getattr(client_class, f"_{operation}_http_info", None)
    if (tree := _parse_helper_ast(http_info_helper)) is not None:
        if (method := _extract_method_from_http_info_ast(tree)) is not None:
            return method

    with_http_info_helper = getattr(client_class, f"_{operation}_with_http_info", None)
    if (tree := _parse_helper_ast(with_http_info_helper)) is not None:
        if (method := _extract_method_from_with_http_info_ast(tree)) is not None:
            return method

    return None


def extract_http_method(client_class: type, operation: str) -> str | None:
    """Extract the uppercase HTTP method for a Huawei Cloud SDK operation without invoking it."""
    return _extract_http_method_cached(client_class, operation)


def classify_operation(
    service_name: str,
    api_version: str,
    client_class: type,
    operation: str,
) -> OperationClassification:
    """Classify an SDK operation into read/write/destructive and recommended MCP tool."""
    http_method = extract_http_method(client_class, operation)
    if http_method is None:
        return OperationClassification("UNKNOWN", "write", "api_write")

    if (service_name, api_version, operation) in READ_ONLY_POST_ALLOWLIST:
        return OperationClassification(http_method, "read", "api_read")

    if (
        http_method in {"GET", "HEAD"}
        and operation.startswith(READ_ONLY_PREFIXES)
        and not any(tok in operation for tok in MUTATING_TOKENS)
    ):
        return OperationClassification(http_method, "read", "api_read")

    if http_method == "DELETE" or operation.startswith(DESTRUCTIVE_PREFIXES):
        return OperationClassification(http_method, "destructive", "api_write")

    return OperationClassification(http_method, "write", "api_write")


def is_read_only_operation(
    service_name: str,
    api_version: str,
    client_class: type,
    operation: str,
) -> bool:
    """Return True when the operation is classified as read-only."""
    return (
        classify_operation(service_name, api_version, client_class, operation).access_level
        == "read"
    )
