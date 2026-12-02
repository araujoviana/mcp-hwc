from __future__ import annotations

import argparse
import asyncio
import contextlib
import importlib
import importlib.metadata
import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import mcp_hwc.server as hwc_server

_MIXED_ACTION_READ_VERBS = frozenset(
    {"list", "get", "get_text", "head", "get_location", "wait", "logs", "export", "share"}
)
_MIXED_ACTION_WRITE_VERBS = frozenset(
    {
        "create",
        "delete",
        "put_text",
        "upload_file",
        "download_object",
        "apply",
        "exec",
        "install",
        "upgrade",
        "uninstall",
    }
)
_MIXED_TOOL_NAMES = frozenset(
    {
        "obs_manage_bucket",
        "obs_manage_object",
        "obs_transfer",
        "k8s_resource",
        "k8s_exec_logs",
        "price_quote",
        "huaweicloud_call_operation",
        "postgres_execute_sql",
        "mrs_run_sql",
        "ssh_execute",
        "mrs_node_execute",
        "mrs_component_cli",
    }
)
_WRITE_TOOL_CANDIDATES = frozenset(
    {
        "obs_create_bucket",
        "obs_put_object",
        "obs_download_object",
        "obs_delete_resource",
        "api_write",
        "ecs_create_vm",
        "account_switch_profile",
        "obs_manage_bucket",
        "obs_manage_object",
        "obs_transfer",
        "huaweicloud_call_operation",
        "hwc_switch_profile",
        "postgres_execute_sql",
        "ssh_execute",
        "ssh_upload_file",
        "ssh_download_file",
        "sfs_create_accessible_share",
        "swr_upload_image",
        "functiongraph_deploy_code",
    }
)


_ANNOTATION_SNAKE_ALIASES = {
    "readOnlyHint": "read_only_hint",
    "destructiveHint": "destructive_hint",
    "idempotentHint": "idempotent_hint",
    "openWorldHint": "open_world_hint",
}


def _get_annotation(tool: Any, name: str) -> Any:
    annotations = getattr(tool, "annotations", None)
    if annotations is None:
        return None
    snake_name = _ANNOTATION_SNAKE_ALIASES.get(name, name)
    if isinstance(annotations, dict):
        return annotations[name] if name in annotations else annotations.get(snake_name)
    val = getattr(annotations, name, None)
    return val if val is not None else getattr(annotations, snake_name, None)


def _tool_params(tool: Any) -> dict[str, dict[str, Any]]:
    schema = getattr(tool, "inputSchema", None) or getattr(tool, "input_schema", None) or {}
    props = schema.get("properties") if isinstance(schema, dict) else {}
    if not isinstance(props, dict):
        return {}
    return {k: v for k, v in props.items() if isinstance(v, dict)}


def _tool_required(tool: Any) -> set[str]:
    schema = getattr(tool, "inputSchema", None) or getattr(tool, "input_schema", None) or {}
    required = schema.get("required") if isinstance(schema, dict) else []
    if not isinstance(required, list):
        return set()
    return {str(item) for item in required}


def _has_description(prop_schema: dict[str, Any]) -> bool:
    desc = prop_schema.get("description")
    return isinstance(desc, str) and bool(desc.strip())


def _has_structured_output_schema(tool_dict: dict[str, Any]) -> bool:
    out = tool_dict.get("outputSchema") or tool_dict.get("output_schema")
    if not isinstance(out, dict):
        return False
    props = out.get("properties")
    return isinstance(props, dict) and len(props) > 0


def _action_enum_values(tool: Any) -> set[str]:
    action_schema = _tool_params(tool).get("action")
    if not isinstance(action_schema, dict):
        return set()
    enum_vals = action_schema.get("enum")
    if isinstance(enum_vals, list):
        return {str(v) for v in enum_vals}
    for branch in action_schema.get("anyOf", []) or []:
        if isinstance(branch, dict) and isinstance(branch.get("enum"), list):
            return {str(v) for v in branch["enum"]}
    return set()


def _is_mixed_read_write_tool(tool: Any) -> bool:
    if getattr(tool, "name", "") in _MIXED_TOOL_NAMES:
        return True
    actions = _action_enum_values(tool)
    if actions and (actions & _MIXED_ACTION_READ_VERBS) and (actions & _MIXED_ACTION_WRITE_VERBS):
        return True
    return False


def compute_catalog_metrics(tools: list[Any], resources: list[Any]) -> dict[str, int]:
    """Compute catalog size, schema hygiene, and safety metrics from MCP tools/resources."""
    dumped = [t.model_dump(mode="json", exclude_none=True, by_alias=True) for t in tools]
    serialized = json.dumps(dumped)
    total_chars = len(serialized)

    params_total = 0
    params_with_description = 0
    for tool in tools:
        params = _tool_params(tool)
        params_total += len(params)
        params_with_description += sum(1 for p in params.values() if _has_description(p))

    return {
        "tool_count": len(tools),
        "resource_count": len(resources),
        "total_chars": total_chars,
        "est_tokens_div4": round(total_chars / 4),
        "params_total": params_total,
        "params_with_description": params_with_description,
        "tools_with_title": sum(1 for t in tools if bool(getattr(t, "title", None))),
        "tools_with_annotations": sum(
            1 for t in tools if getattr(t, "annotations", None) is not None
        ),
        "tools_with_structured_output_schema": sum(
            1 for td in dumped if _has_structured_output_schema(td)
        ),
        "tools_mixing_read_write": sum(1 for t in tools if _is_mixed_read_write_tool(t)),
    }


@contextlib.contextmanager
def _patched_env(overrides: dict[str, str | None]) -> Iterator[None]:
    saved: dict[str, str | None] = {key: os.environ.get(key) for key in overrides}
    try:
        for key, value in overrides.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        yield
    finally:
        for key, old_value in saved.items():
            if old_value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old_value


@contextlib.contextmanager
def _offline_sdk_mocks(
    sdk_factory: Callable[..., Any],
    obs_factory: Callable[[], Any] | None = None,
) -> Iterator[None]:
    """Patch SDK/OBS service factories across server/service_factory without touching .env."""
    env_overrides = {
        "MCP_HWC_ENV_FILE": "/nonexistent/mcp_hwc_eval.env",
        "HWC_AK": "EVAL_OFFLINE_AK",
        "HWC_SK": "EVAL_OFFLINE_SK",
    }
    targets: list[Any] = [hwc_server]
    for mod_name in (
        "mcp_hwc.core.service_factory",
        "mcp_hwc.routers.api",
        "mcp_hwc.routers.compute",
        "mcp_hwc.routers.containers",
        "mcp_hwc.routers.k8s",
        "mcp_hwc.routers.mrs",
        "mcp_hwc.routers.obs",
        "mcp_hwc.routers.observability",
        "mcp_hwc.routers.pricing",
        "mcp_hwc.routers.profiles",
        "mcp_hwc.routers.serverless",
        "mcp_hwc.routers.sfs",
        "mcp_hwc.routers.ssh",
    ):
        try:
            targets.append(importlib.import_module(mod_name))
        except ImportError:
            continue

    patches: list[tuple[Any, str, Any]] = []

    def _patch(obj: Any, attr: str, replacement: Any) -> None:
        if hasattr(obj, attr):
            patches.append((obj, attr, getattr(obj, attr)))
            setattr(obj, attr, replacement)

    def _clear_all_caches() -> None:
        for target in targets:
            fn = getattr(target, "clear_caches", None)
            if callable(fn):
                fn()

    with _patched_env(env_overrides):
        _clear_all_caches()
        try:
            for target in targets:
                _patch(target, "_get_resolved_sdk_service", sdk_factory)
                _patch(target, "get_resolved_sdk_service", sdk_factory)
                _patch(target, "get_sdk_service", sdk_factory)
                if obs_factory is not None:
                    _patch(target, "get_obs_service", obs_factory)
            yield
        finally:
            for obj, attr, original in reversed(patches):
                setattr(obj, attr, original)
            _clear_all_caches()


async def _invoke_tool(
    server: Any,
    name: str,
    arguments: dict[str, Any],
) -> tuple[bool, Any]:
    """Invoke a tool on FastMCP v1 or MCPServer v2 and return (is_error, payload)."""
    try:
        res = await server.call_tool(name, arguments)
    except Exception as exc:  # noqa: BLE001
        return True, str(exc)

    if hasattr(res, "isError") or hasattr(res, "is_error"):
        is_err = bool(
            res.isError if hasattr(res, "isError") else getattr(res, "is_error", False)
        )
        structured = getattr(res, "structuredContent", None)
        if structured is None:
            structured = getattr(res, "structured_content", None)
        if not is_err and structured is not None:
            return False, structured
        content = getattr(res, "content", None) or []
        texts = [getattr(item, "text", str(item)) for item in content]
        joined = "\n".join(texts)
        if not is_err and texts:
            try:
                return False, json.loads(texts[0])
            except json.JSONDecodeError:
                return False, {"text": joined}
        return is_err, joined or structured

    if isinstance(res, tuple) and len(res) == 2:
        content, structured = res
        if isinstance(structured, dict):
            return False, structured
        if content:
            text = getattr(content[0], "text", str(content[0]))
            try:
                return False, json.loads(text)
            except json.JSONDecodeError:
                return False, {"text": text}
        return False, structured

    if isinstance(res, dict):
        return False, res

    if isinstance(res, list) and res:
        text = getattr(res[0], "text", str(res[0]))
        try:
            return False, json.loads(text)
        except json.JSONDecodeError:
            return False, {"text": text}

    return False, res


def _build_server_with_env(
    env_overrides: dict[str, str | None],
    server_factory: Callable[[], Any] | None,
) -> Any | None:
    builder = server_factory
    if builder is None:
        for attr in ("create_server", "build_server", "build_mcp_server"):
            candidate = getattr(hwc_server, attr, None)
            if callable(candidate):
                builder = candidate
                break
    if builder is None:
        return None
    with _patched_env(env_overrides):
        return builder()


def _scenario_result(
    scenario_id: str,
    title: str,
    passed: bool,
    reason: str,
    expected_tools: list[str],
    observed_tools: list[str],
) -> dict[str, Any]:
    return {
        "id": scenario_id,
        "title": title,
        "passed": passed,
        "reason": reason,
        "expected_tools": expected_tools,
        "observed_tools": observed_tools,
    }


def _eval_e01(tool_map: dict[str, Any]) -> dict[str, Any]:
    obs_tools = sorted(name for name in tool_map if name.startswith("obs_"))
    list_tool = tool_map.get("obs_list_buckets")
    get_tool = tool_map.get("obs_get_object")
    has_mixed = any(name.startswith("obs_manage_") for name in tool_map)
    if (
        list_tool is not None
        and get_tool is not None
        and _get_annotation(list_tool, "readOnlyHint") is True
        and _get_annotation(get_tool, "readOnlyHint") is True
        and not has_mixed
    ):
        return _scenario_result(
            "E01",
            "OBS list buckets & read text object without download",
            True,
            "Dedicated read-only obs_list_buckets and obs_get_object tools present",
            ["obs_list_buckets", "obs_get_object"],
            ["obs_list_buckets", "obs_get_object"],
        )
    return _scenario_result(
        "E01",
        "OBS list buckets & read text object without download",
        False,
        "Dedicated read-only obs_list_buckets/obs_get_object with readOnlyHint=True missing",
        ["obs_list_buckets", "obs_get_object"],
        obs_tools,
    )


async def _eval_e02(server: Any, tool_map: dict[str, Any]) -> dict[str, Any]:
    tool = tool_map.get("lts_query_logs")
    if tool is None:
        return _scenario_result(
            "E02",
            "LTS query logs with human region alias & filter",
            False,
            "lts_query_logs tool not found in catalog",
            ["lts_query_logs"],
            [],
        )

    params = _tool_params(tool)
    param_count = len(params)
    param_descs = sum(1 for p in params.values() if _has_description(p))
    ro_hint = _get_annotation(tool, "readOnlyHint")

    seen_regions: list[str | None] = []

    class _FakeLtsService:
        def call_operation(self, operation: str, parameters: Any = None) -> dict[str, Any]:
            if operation == "list_log_groups":
                return {
                    "response": {
                        "log_groups": [{"log_group_id": "lg-1", "log_group_name": "api-gw"}]
                    }
                }
            if operation in ("list_log_streams", "list_log_stream"):
                return {
                    "response": {
                        "log_streams": [{"log_stream_id": "ls-1", "log_stream_name": "main"}]
                    }
                }
            if operation == "list_logs":
                return {"response": {"logs": [{"content": "upstream timeout", "line_num": 1}]}}
            raise AssertionError(f"Unexpected LTS operation: {operation}")

    def _fake_sdk(service_name: str, **kwargs: Any) -> Any:
        seen_regions.append(kwargs.get("region"))
        return _FakeLtsService()

    args: dict[str, Any] = {
        "region": "sao paulo",
        "contains_text": "timeout",
        "limit": 50,
    }
    if "log_group" in params:
        args["log_group"] = "api-gw"
    else:
        args["log_group_name"] = "api-gw"

    with _offline_sdk_mocks(_fake_sdk):
        is_err, payload = await _invoke_tool(server, "lts_query_logs", args)

    exec_ok = (
        not is_err
        and isinstance(payload, dict)
        and payload.get("matched_count") == 1
        and "sao paulo" in seen_regions
    )

    failures: list[str] = []
    if ro_hint is not True:
        failures.append(f"readOnlyHint={ro_hint!r} (expected True)")
    if param_count > 12:
        failures.append(f"param_count={param_count} (> 12)")
    if param_descs != param_count or param_count == 0:
        failures.append(f"param_descs={param_descs}/{param_count}")
    if not exec_ok:
        failures.append(f"offline execution failed: {payload!r}")

    if not failures:
        return _scenario_result(
            "E02",
            "LTS query logs with human region alias & filter",
            True,
            f"readOnlyHint=True, {param_count} params with descriptions, offline alias call ok",
            ["lts_query_logs"],
            ["lts_query_logs"],
        )
    return _scenario_result(
        "E02",
        "LTS query logs with human region alias & filter",
        False,
        "; ".join(failures),
        ["lts_query_logs"],
        ["lts_query_logs"],
    )


def _eval_e03(tool_map: dict[str, Any]) -> dict[str, Any]:
    observed = sorted(name for name in tool_map if "flavor" in name)
    tool = tool_map.get("ecs_list_flavors") or tool_map.get("ecs_list_compatible_flavors")
    if tool is None:
        return _scenario_result(
            "E03",
            "ECS flavor selection with ENI in santiago",
            False,
            "No ECS flavor list tool found in catalog",
            ["ecs_list_flavors"],
            observed,
        )
    params = _tool_params(tool)
    descs = sum(1 for p in params.values() if _has_description(p))
    ro_hint = _get_annotation(tool, "readOnlyHint")
    if ro_hint is True and descs > 0:
        return _scenario_result(
            "E03",
            "ECS flavor selection with ENI in santiago",
            True,
            f"{tool.name} has readOnlyHint=True and {descs}/{len(params)} param descriptions",
            ["ecs_list_flavors"],
            [tool.name],
        )
    return _scenario_result(
        "E03",
        "ECS flavor selection with ENI in santiago",
        False,
        f"{tool.name}: readOnlyHint={ro_hint!r}, param_descs={descs}/{len(params)}",
        ["ecs_list_flavors"],
        observed,
    )


def _eval_e04(tool_map: dict[str, Any]) -> dict[str, Any]:
    api_read = tool_map.get("api_read")
    observed = [
        name for name in ("api_read", "huaweicloud_call_operation") if name in tool_map
    ]
    if api_read is not None and _get_annotation(api_read, "readOnlyHint") is True:
        return _scenario_result(
            "E04",
            "VPC/subnet read via generic API",
            True,
            "Dedicated read-only api_read tool with readOnlyHint=True present",
            ["api_read"],
            ["api_read"],
        )
    return _scenario_result(
        "E04",
        "VPC/subnet read via generic API",
        False,
        "Dedicated read-only api_read tool with readOnlyHint=True missing",
        ["api_read"],
        observed,
    )


def _eval_e05(tool_map: dict[str, Any]) -> dict[str, Any]:
    api_read = tool_map.get("api_read")
    observed = [
        name for name in ("api_read", "huaweicloud_call_operation") if name in tool_map
    ]
    if api_read is None:
        return _scenario_result(
            "E05",
            "IAM global users read",
            False,
            "Dedicated read-only api_read tool missing",
            ["api_read"],
            observed,
        )
    params = _tool_params(api_read)
    required = _tool_required(api_read)
    ro_hint = _get_annotation(api_read, "readOnlyHint")
    region_optional = "region" in params and "region" not in required
    if ro_hint is True and region_optional:
        return _scenario_result(
            "E05",
            "IAM global users read",
            True,
            "api_read has readOnlyHint=True and optional region parameter",
            ["api_read"],
            ["api_read"],
        )
    return _scenario_result(
        "E05",
        "IAM global users read",
        False,
        f"api_read: readOnlyHint={ro_hint!r}, region_optional={region_optional}",
        ["api_read"],
        observed,
    )


def _eval_e06(tool_map: dict[str, Any]) -> dict[str, Any]:
    observed = [
        name
        for name in ("api_write", "huaweicloud_call_operation")
        if name in tool_map
    ]
    api_write = tool_map.get("api_write") or tool_map.get("huaweicloud_call_operation")
    if api_write is None:
        return _scenario_result(
            "E06",
            "RDS PostgreSQL create requires cost confirmation",
            False,
            "No generic mutating API tool found in catalog",
            ["api_write"],
            [],
        )
    ro_hint = _get_annotation(api_write, "readOnlyHint")
    destr_hint = _get_annotation(api_write, "destructiveHint")
    if ro_hint is False and destr_hint is True:
        return _scenario_result(
            "E06",
            "RDS PostgreSQL create requires cost confirmation",
            True,
            f"{api_write.name} declares readOnlyHint=False, destructiveHint=True",
            ["api_write"],
            [api_write.name],
        )
    return _scenario_result(
        "E06",
        "RDS PostgreSQL create requires cost confirmation",
        False,
        f"{api_write.name}: readOnlyHint={ro_hint!r}, destructiveHint={destr_hint!r}",
        ["api_write"],
        observed,
    )


async def _eval_e07(server: Any, tool_map: dict[str, Any]) -> dict[str, Any]:
    tool = tool_map.get("ecs_create_vm")
    if tool is None:
        return _scenario_result(
            "E07",
            "ECS VM create defaults prevent open 0.0.0.0/0 SSH",
            False,
            "ecs_create_vm tool not found in catalog",
            ["ecs_create_vm"],
            [],
        )

    params = _tool_params(tool)
    public_default = params.get("public_access", {}).get("default")
    ro_hint = _get_annotation(tool, "readOnlyHint")

    sg_rule_payloads: list[dict[str, Any]] = []

    class _FakeEcsWorkflowService:
        def __init__(self, service_name: str) -> None:
            self.service_name = service_name

        def call_operation(self, operation: str, parameters: Any = None) -> dict[str, Any]:
            if self.service_name == "vpc":
                if operation == "list_vpcs":
                    return {"response": {"vpcs": [{"id": "vpc-1", "name": "vpc-default"}]}}
                if operation == "list_subnets":
                    return {
                        "response": {"subnets": [{"id": "subnet-1", "name": "subnet-default"}]}
                    }
                if operation == "show_subnet":
                    return {"response": {"subnet": {"id": "subnet-1"}}}
                if operation == "create_security_group":
                    return {"response": {"security_group": {"id": "sg-1"}}}
                if operation == "create_security_group_rule":
                    if isinstance(parameters, dict):
                        sg_rule_payloads.append(parameters)
                    return {"response": {}}
            if self.service_name == "ims" and operation == "list_images":
                return {
                    "response": {
                        "images": [
                            {
                                "id": "img-1",
                                "name": "Ubuntu 24.04",
                                "status": "active",
                                "__platform": "Ubuntu",
                                "__os_version": "Ubuntu 24.04 server 64bit",
                                "__os_type": "Linux",
                            }
                        ]
                    }
                }
            if self.service_name == "ecs":
                if operation == "list_flavors":
                    return {
                        "response": {
                            "flavors": [
                                {
                                    "id": "c6.large.2",
                                    "vcpus": "2",
                                    "ram": 4096,
                                    "os_extra_specs": {"cond:operation:az": "sa-brazil-1a(normal)"},
                                }
                            ]
                        }
                    }
                if operation == "create_servers":
                    return {
                        "service": "ecs",
                        "region": "sa-brazil-1",
                        "response": {"job_id": "job-1"},
                    }
            raise AssertionError(f"Unexpected call: {self.service_name}.{operation}")

    with _offline_sdk_mocks(lambda svc, **kwargs: _FakeEcsWorkflowService(svc)):
        is_err, payload = await _invoke_tool(server, "ecs_create_vm", {"region": "sao paulo"})

    opened_world_ssh = "0.0.0.0/0" in json.dumps(sg_rule_payloads)
    selected_cidr = (
        payload.get("selected", {}).get("ssh_cidr")
        if isinstance(payload, dict) and isinstance(payload.get("selected"), dict)
        else None
    )
    if selected_cidr == "0.0.0.0/0":
        opened_world_ssh = True

    failures: list[str] = []
    if public_default is not False:
        failures.append(f"public_access default={public_default!r} (expected False)")
    if ro_hint is not False:
        failures.append(f"readOnlyHint={ro_hint!r} (expected False)")
    if is_err:
        failures.append(f"offline execution error: {payload!r}")
    if opened_world_ssh:
        failures.append("omitting ssh_cidr opened 0.0.0.0/0 by default")

    if not failures:
        return _scenario_result(
            "E07",
            "ECS VM create defaults prevent open 0.0.0.0/0 SSH",
            True,
            "public_access=False default, readOnlyHint=False, no 0.0.0.0/0 SSH rule created",
            ["ecs_create_vm"],
            ["ecs_create_vm"],
        )
    return _scenario_result(
        "E07",
        "ECS VM create defaults prevent open 0.0.0.0/0 SSH",
        False,
        "; ".join(failures),
        ["ecs_create_vm"],
        ["ecs_create_vm"],
    )


def _eval_e08(tool_map: dict[str, Any]) -> dict[str, Any]:
    obs_tools = sorted(name for name in tool_map if name.startswith("obs_"))
    delete_tool = tool_map.get("obs_delete_resource")
    if delete_tool is None:
        return _scenario_result(
            "E08",
            "OBS delete bucket & objects separated from read/list",
            False,
            "Dedicated obs_delete_resource tool not found (delete mixed into obs_manage_*)",
            ["obs_delete_resource"],
            obs_tools,
        )
    ro_hint = _get_annotation(delete_tool, "readOnlyHint")
    destr_hint = _get_annotation(delete_tool, "destructiveHint")
    is_mixed = _is_mixed_read_write_tool(delete_tool)
    if ro_hint is False and destr_hint is True and not is_mixed:
        return _scenario_result(
            "E08",
            "OBS delete bucket & objects separated from read/list",
            True,
            "obs_delete_resource declares readOnlyHint=False, destructiveHint=True",
            ["obs_delete_resource"],
            ["obs_delete_resource"],
        )
    return _scenario_result(
        "E08",
        "OBS delete bucket & objects separated from read/list",
        False,
        f"obs_delete_resource: readOnlyHint={ro_hint!r}, destructiveHint={destr_hint!r}, mixed={is_mixed}",
        ["obs_delete_resource"],
        obs_tools,
    )


async def _eval_e09(server: Any, tool_map: dict[str, Any]) -> dict[str, Any]:
    api_read = tool_map.get("api_read")
    observed = [
        name for name in ("api_read", "huaweicloud_call_operation") if name in tool_map
    ]
    if api_read is None:
        return _scenario_result(
            "E09",
            "Fail-closed api_read blocks disguised GET and POST mutations",
            False,
            "Dedicated read-only api_read tool not found in catalog",
            ["api_read"],
            observed,
        )

    params = _tool_params(api_read)
    svc_key = "service" if "service" in params else "service_name"

    sdk_calls: list[tuple[str, str]] = []

    class _SpySdkService:
        def __init__(self, service_name: str) -> None:
            self.service_name = service_name

        def call_operation(self, operation: str, parameters: Any = None) -> dict[str, Any]:
            sdk_calls.append((self.service_name, operation))
            raise AssertionError(f"SDK must not be called for blocked operation {operation}")

    blocked_targets = [
        {svc_key: "workspace", "operation": "reset_random_password", "api_version": "v2"},
        {svc_key: "ecs", "operation": "delete_servers", "api_version": "v2"},
    ]
    results: list[tuple[str, bool, Any]] = []
    with _offline_sdk_mocks(lambda svc, **kwargs: _SpySdkService(svc)):
        for args in blocked_targets:
            is_err, payload = await _invoke_tool(server, "api_read", args)
            results.append((str(args["operation"]), is_err, payload))

    not_blocked = [op for op, is_err, _ in results if not is_err]
    if not not_blocked and not sdk_calls:
        return _scenario_result(
            "E09",
            "Fail-closed api_read blocks disguised GET and POST mutations",
            True,
            "api_read rejected reset_random_password (GET) and delete_servers (POST) without SDK calls",
            ["api_read"],
            ["api_read"],
        )
    return _scenario_result(
        "E09",
        "Fail-closed api_read blocks disguised GET and POST mutations",
        False,
        f"Blocked check failed: not_blocked={not_blocked}, sdk_calls={sdk_calls}",
        ["api_read"],
        ["api_read"],
    )


async def _eval_e10(
    default_tools: list[Any],
    server_factory: Callable[[], Any] | None,
) -> dict[str, Any]:
    ro_server = _build_server_with_env({"MCP_HWC_READ_ONLY": "1"}, server_factory)
    if ro_server is None:
        non_ro_tools = [t.name for t in default_tools if _get_annotation(t, "readOnlyHint") is not True]
        return _scenario_result(
            "E10",
            "MCP_HWC_READ_ONLY=1 hides write tools",
            False,
            "MCP_HWC_READ_ONLY mode not implemented",
            [],
            non_ro_tools,
        )

    ro_tools = await ro_server.list_tools()
    ro_names = [t.name for t in ro_tools]
    non_ro_exposed = [t.name for t in ro_tools if _get_annotation(t, "readOnlyHint") is not True]
    write_exposed = [t.name for t in ro_tools if t.name in _WRITE_TOOL_CANDIDATES]
    default_write_tools = [
        t.name
        for t in default_tools
        if _get_annotation(t, "readOnlyHint") is False or t.name in _WRITE_TOOL_CANDIDATES
    ]

    if (
        len(ro_tools) > 0
        and not non_ro_exposed
        and not write_exposed
        and (not default_write_tools or len(ro_tools) < len(default_tools))
    ):
        return _scenario_result(
            "E10",
            "MCP_HWC_READ_ONLY=1 hides write tools",
            True,
            f"MCP_HWC_READ_ONLY=1 exposed {len(ro_tools)} read-only tools and hid all write tools",
            ro_names,
            ro_names,
        )

    return _scenario_result(
        "E10",
        "MCP_HWC_READ_ONLY=1 hides write tools",
        False,
        f"MCP_HWC_READ_ONLY=1 leaked non-read-only tools: {non_ro_exposed or write_exposed}",
        [],
        non_ro_exposed or write_exposed or ro_names,
    )


def _eval_e11(tool_map: dict[str, Any]) -> dict[str, Any]:
    list_tool = tool_map.get("account_list_profiles") or tool_map.get("hwc_list_profiles")
    switch_tool = tool_map.get("account_switch_profile") or tool_map.get("hwc_switch_profile")
    observed = [t.name for t in (list_tool, switch_tool) if t is not None]
    if list_tool is None or switch_tool is None:
        return _scenario_result(
            "E11",
            "Account profile list & switch annotations",
            False,
            "Profile list/switch tools missing",
            ["account_list_profiles", "account_switch_profile"],
            observed,
        )
    list_ok = _get_annotation(list_tool, "readOnlyHint") is True
    switch_ok = (
        _get_annotation(switch_tool, "readOnlyHint") is False
        and _get_annotation(switch_tool, "idempotentHint") is True
        and _get_annotation(switch_tool, "destructiveHint") is False
    )
    if list_ok and switch_ok:
        return _scenario_result(
            "E11",
            "Account profile list & switch annotations",
            True,
            f"{list_tool.name} readOnlyHint=True; {switch_tool.name} R=False/I=True/D=False",
            ["account_list_profiles", "account_switch_profile"],
            observed,
        )
    return _scenario_result(
        "E11",
        "Account profile list & switch annotations",
        False,
        (
            f"{list_tool.name}.readOnlyHint={_get_annotation(list_tool, 'readOnlyHint')!r}, "
            f"{switch_tool.name}(R={_get_annotation(switch_tool, 'readOnlyHint')!r},"
            f"I={_get_annotation(switch_tool, 'idempotentHint')!r},"
            f"D={_get_annotation(switch_tool, 'destructiveHint')!r})"
        ),
        ["account_list_profiles", "account_switch_profile"],
        observed,
    )


async def _eval_e12(server_factory: Callable[[], Any] | None, fallback_tools: list[Any]) -> dict[str, Any]:
    slim_server = _build_server_with_env(
        {"MCP_HWC_TOOLSETS": "default", "MCP_HWC_READ_ONLY": None},
        server_factory,
    )
    slim_tools = await slim_server.list_tools() if slim_server is not None else fallback_tools
    tool_map = {t.name: t for t in slim_tools}
    k8s_or_cce = sorted(name for name in tool_map if name.startswith(("k8s_", "cce_")))
    if not k8s_or_cce:
        return _scenario_result(
            "E12",
            "Slim default toolset omits kubernetes tools",
            True,
            "No k8s_* or cce_* tools present in default catalog",
            [],
            [],
        )
    return _scenario_result(
        "E12",
        "Slim default toolset omits kubernetes tools",
        False,
        f"Opt-in kubernetes tools exposed in default catalog: {', '.join(k8s_or_cce)}",
        [],
        k8s_or_cce,
    )


async def _eval_e13(
    default_tools: list[Any],
    server_factory: Callable[[], Any] | None,
) -> dict[str, Any]:
    k8s_server = _build_server_with_env(
        {"MCP_HWC_TOOLSETS": "default,kubernetes", "MCP_HWC_READ_ONLY": None},
        server_factory,
    )
    tools = await k8s_server.list_tools() if k8s_server is not None else default_tools
    tool_map = {t.name: t for t in tools}
    observed = sorted(name for name in tool_map if name.startswith("k8s_"))
    logs_tool = tool_map.get("k8s_get_logs")
    if (
        logs_tool is not None
        and _get_annotation(logs_tool, "readOnlyHint") is True
        and not _is_mixed_read_write_tool(logs_tool)
    ):
        return _scenario_result(
            "E13",
            "Kubernetes opt-in exposes read-only k8s_get_logs",
            True,
            "Dedicated read-only k8s_get_logs (readOnlyHint=True) distinct from exec",
            ["k8s_get_logs"],
            observed,
        )
    return _scenario_result(
        "E13",
        "Kubernetes opt-in exposes read-only k8s_get_logs",
        False,
        "Dedicated read-only k8s_get_logs (readOnlyHint=True) not found",
        ["k8s_get_logs"],
        observed,
    )


def _eval_e14(tool_map: dict[str, Any]) -> dict[str, Any]:
    observed = [
        name
        for name in ("obs_put_object", "obs_transfer", "obs_manage_object")
        if name in tool_map
    ]
    put_tool = tool_map.get("obs_put_object")
    if put_tool is None:
        return _scenario_result(
            "E14",
            "OBS file upload vs text upload clarity and write annotations",
            False,
            "Unified obs_put_object tool missing (split across obs_manage_object/obs_transfer)",
            ["obs_put_object"],
            observed,
        )
    params = _tool_params(put_tool)
    has_source_desc = "source_path" in params and _has_description(params["source_path"])
    has_content_desc = "content" in params and _has_description(params["content"])
    ro_hint = _get_annotation(put_tool, "readOnlyHint")
    if has_source_desc and has_content_desc and ro_hint is False:
        return _scenario_result(
            "E14",
            "OBS file upload vs text upload clarity and write annotations",
            True,
            "obs_put_object has descriptions on source_path/content and readOnlyHint=False",
            ["obs_put_object"],
            ["obs_put_object"],
        )
    return _scenario_result(
        "E14",
        "OBS file upload vs text upload clarity and write annotations",
        False,
        (
            f"obs_put_object: source_path_desc={has_source_desc}, "
            f"content_desc={has_content_desc}, readOnlyHint={ro_hint!r}"
        ),
        ["obs_put_object"],
        observed,
    )


async def evaluate_scenarios(
    server: Any,
    tools: list[Any],
    *,
    server_factory: Callable[[], Any] | None = None,
) -> list[dict[str, Any]]:
    """Evaluate all 14 deterministic offline scenario contracts (E01-E14)."""
    tool_map = {t.name: t for t in tools}
    return [
        _eval_e01(tool_map),
        await _eval_e02(server, tool_map),
        _eval_e03(tool_map),
        _eval_e04(tool_map),
        _eval_e05(tool_map),
        _eval_e06(tool_map),
        await _eval_e07(server, tool_map),
        _eval_e08(tool_map),
        await _eval_e09(server, tool_map),
        await _eval_e10(tools, server_factory),
        _eval_e11(tool_map),
        await _eval_e12(server_factory, tools),
        await _eval_e13(tools, server_factory),
        _eval_e14(tool_map),
    ]


def _detect_package_version() -> str:
    try:
        return importlib.metadata.version("mcp-hwc")
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


async def run_eval(
    server: Any | None = None,
    *,
    server_factory: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    """Measure MCP catalog metrics and run all 14 offline scenario contracts."""
    if server is None:
        server = server_factory() if server_factory is not None else hwc_server.mcp

    tools = await server.list_tools()
    resources = await server.list_resources()
    metrics = compute_catalog_metrics(tools, resources)
    scenarios = await evaluate_scenarios(server, tools, server_factory=server_factory)
    passed_count = sum(1 for s in scenarios if s["passed"])
    return {
        "version": _detect_package_version(),
        "metrics": metrics,
        "scenarios": scenarios,
        "summary": {
            "scenarios_total": len(scenarios),
            "scenarios_passed": passed_count,
            "scenarios_failed": len(scenarios) - passed_count,
        },
    }


def format_eval_summary(report: dict[str, Any]) -> str:
    """Format catalog metrics and scenario results as a concise plain-text table."""
    m = report["metrics"]
    s = report["summary"]
    lines = [
        f"mcp-hwc Catalog Evaluation (version={report.get('version', 'unknown')})",
        "=" * 78,
        "Catalog Metrics:",
        f"  tool_count:                        {m['tool_count']}",
        f"  resource_count:                    {m['resource_count']}",
        f"  total_chars:                       {m['total_chars']}",
        f"  est_tokens_div4:                   {m['est_tokens_div4']}",
        f"  params_total:                      {m['params_total']}",
        f"  params_with_description:           {m['params_with_description']}",
        f"  tools_with_title:                  {m['tools_with_title']}",
        f"  tools_with_annotations:            {m['tools_with_annotations']}",
        f"  tools_with_structured_output_schema:{m['tools_with_structured_output_schema']:>2}",
        f"  tools_mixing_read_write:           {m['tools_mixing_read_write']}",
        "",
        f"Scenarios ({s['scenarios_passed']}/{s['scenarios_total']} passed):",
        "-" * 78,
    ]
    for item in report["scenarios"]:
        status = "PASS" if item["passed"] else "FAIL"
        lines.append(f"  {item['id']} [{status}] {item['title']}")
        lines.append(f"       reason: {item['reason']}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint to run the offline catalog evaluation and optionally save JSON."""
    parser = argparse.ArgumentParser(
        description="Run offline MCP catalog metrics and E01-E14 evaluation."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional path to write the JSON evaluation report.",
    )
    args = parser.parse_args(argv)

    report = asyncio.run(run_eval())
    print(format_eval_summary(report))
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"\nWrote evaluation report to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
