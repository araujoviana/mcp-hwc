from __future__ import annotations

import time
from typing import Annotated, Literal

from mcp.types import ToolAnnotations
from pydantic import Field

from mcp_hwc.core import service_factory
from mcp_hwc.core.errors import HelperToolError
from mcp_hwc.core.output_limits import MaxOutputChars
from mcp_hwc.core.response_compaction import (
    DEFAULT_MAX_ITEMS,
    compact_to_budget,
    slim_call_result,
)
from mcp_hwc.core.sdk_classification import classify_operation
from mcp_hwc.core.sdk_service import (
    list_supported_services,
    resolve_service_spec,
)
from mcp_hwc.core.tool_registry import ToolRegistry
from mcp_hwc.schemas.outputs import (
    ApiCallOutput,
    OperationDescribeOutput,
    OperationListOutput,
    ServiceListOutput,
    WaitConditionOutput,
)
from mcp_hwc.utils.polling import (
    DEFAULT_POLL_INTERVAL_SECONDS,
    extract_path_value,
    resolve_poll_interval,
    sleep_before_next_poll,
    wait_condition_matches,
    wait_for_service_value,
)

_RO_LOCAL = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)
_RO_CLOUD = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True
)
_DESTRUCTIVE_CLOUD = ToolAnnotations(
    readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=True
)


def api_list_services(
    query: Annotated[
        str | None,
        Field(description="Filter by service name or alias; adds versions and prerequisites."),
    ] = None,
) -> ServiceListOutput:
    """List supported Huawei Cloud services (194 SDKs). Pass a query for details."""

    def run() -> dict[str, object]:
        result = list_supported_services(query=query)
        for service in result.get("services", []):
            if isinstance(service, dict) and service.get("service") == "ecs":
                service["workflow_tools"] = ["ecs_create_vm", "ecs_list_flavors"]
        result["tooling_notes"] = [
            "Inspect operations with api_list_operations and api_describe_operation.",
            "Use api_read for verified read-only SDK calls and api_write for mutations.",
        ]
        return result

    return ServiceListOutput.model_validate(service_factory._run_tool_call(run))


def api_list_operations(
    service: Annotated[
        str,
        Field(description="Service name or alias (e.g. vpc, iam, rds)."),
    ],
    query: Annotated[
        str | None,
        Field(description="Filter operation names."),
    ] = None,
    access_level: Annotated[
        Literal["all", "read", "write", "destructive"],
        Field(description="Filter by access level."),
    ] = "all",
    limit: Annotated[
        int,
        Field(description="Max results (1-500).", ge=1, le=500),
    ] = 100,
    offset: Annotated[
        int,
        Field(description="Pagination offset.", ge=0),
    ] = 0,
    api_version: Annotated[
        str | None,
        Field(description="API version override."),
    ] = None,
) -> OperationListOutput:
    """List SDK operations and capability counts for any Huawei Cloud service."""

    def run() -> dict[str, object]:
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        if offset < 0:
            raise ValueError("offset must be zero or greater")

        resolved_spec = resolve_service_spec(service, api_version)
        sdk_svc = service_factory.get_sdk_service(
            resolved_spec.name,
            api_version=resolved_spec.api_version,
        )
        all_ops = sdk_svc._operations()
        query_text = query.strip().lower() if query else None

        summary = {"read": 0, "write": 0, "destructive": 0}
        matched: list[dict[str, str]] = []
        for op_name in all_ops:
            cls = classify_operation(
                resolved_spec.name,
                resolved_spec.api_version,
                resolved_spec.client_class,
                op_name,
            )
            summary[cls.access_level] += 1
            if query_text and query_text not in op_name.lower():
                continue
            if access_level != "all" and cls.access_level != access_level:
                continue
            matched.append(
                {
                    "name": op_name,
                    "access_level": cls.access_level,
                    "http_method": cls.http_method,
                }
            )

        page = matched[offset : offset + limit]
        return {
            "service": resolved_spec.name,
            "api_version": resolved_spec.api_version,
            "total_count": len(matched),
            "returned_count": len(page),
            "offset": offset,
            "limit": limit,
            "summary": summary,
            "operations": page,
        }

    return OperationListOutput.model_validate(service_factory._run_tool_call(run))


def api_describe_operation(
    service: Annotated[
        str,
        Field(description="Service name or alias."),
    ],
    operation: Annotated[
        str,
        Field(description="SDK operation name."),
    ],
    api_version: Annotated[
        str | None,
        Field(description="API version override."),
    ] = None,
    dense_only: Annotated[
        bool,
        Field(description="Compact signature only (false for full schema)."),
    ] = True,
) -> OperationDescribeOutput:
    """Inspect request schema, HTTP method, and access level for an SDK operation."""

    def run() -> dict[str, object]:
        resolved_spec = resolve_service_spec(service, api_version)
        sdk_svc = service_factory.get_sdk_service(
            resolved_spec.name,
            api_version=resolved_spec.api_version,
        )
        described = sdk_svc.describe_operation(
            operation=operation,
            max_depth=4,
            dense_only=dense_only,
        )
        normalized_op = str(described["operation"])
        cls = classify_operation(
            resolved_spec.name,
            resolved_spec.api_version,
            resolved_spec.client_class,
            normalized_op,
        )
        described["http_method"] = cls.http_method
        described["access_level"] = cls.access_level
        described["recommended_tool"] = cls.recommended_tool
        return described

    return OperationDescribeOutput.model_validate(service_factory._run_tool_call(run))


def _resolve_classification(
    service_name: str,
    operation: str,
    api_version: str | None,
    sdk_svc: object,
) -> tuple[str, str, object]:
    spec = getattr(sdk_svc, "_spec", None)
    if spec is not None and hasattr(spec, "client_class"):
        resolved_name = spec.name
        resolved_ver = spec.api_version
        client_class = spec.client_class
    else:
        resolved = resolve_service_spec(service_name, api_version)
        resolved_name = resolved.name
        resolved_ver = resolved.api_version
        client_class = resolved.client_class

    normalized_op = operation.strip()
    if not normalized_op:
        raise ValueError("operation cannot be empty")
    cls = classify_operation(resolved_name, resolved_ver, client_class, normalized_op)
    return resolved_name, normalized_op, cls


def api_read(
    service: Annotated[
        str,
        Field(description="Service name or alias."),
    ],
    operation: Annotated[
        str,
        Field(description="Read-only SDK operation."),
    ],
    region: Annotated[
        str | None,
        Field(description="Region code or alias."),
    ] = None,
    parameters: Annotated[
        dict[str, object] | None,
        Field(description="Operation parameters."),
    ] = None,
    fields: Annotated[
        list[str] | None,
        Field(
            description=(
                "Keep only these keys, e.g. ['id','name'] or dotted paths like "
                "'security_groups.name'. Strongly reduces large lists."
            )
        ),
    ] = None,
    max_items: Annotated[
        int | None,
        Field(
            description="Max items per list. Default 20, or no cap when fields is set (0=no cap).",
            ge=0,
        ),
    ] = None,
    max_output_chars: MaxOutputChars = None,
    api_version: Annotated[
        str | None,
        Field(description="API version override."),
    ] = None,
) -> ApiCallOutput:
    """Execute a verified read-only Huawei Cloud SDK operation (fail-closed)."""

    def run() -> dict[str, object]:
        resolved_service = service_factory.get_resolved_sdk_service(
            service,
            api_version=api_version,
            region=service_factory.resolve_sdk_region(region, parameters, None),
        )
        svc_name, normalized_op, cls = _resolve_classification(
            service, operation, api_version, resolved_service
        )
        if cls.access_level != "read":
            raise ValueError(
                f"Operation '{svc_name}.{normalized_op}' is classified as {cls.access_level} "
                f"({cls.http_method}) and is blocked by api_read. Use api_write instead."
            )

        result = resolved_service.call_operation(
            operation=normalized_op,
            parameters=parameters,
            fields=fields,
        )
        item_cap = max_items if max_items is not None else (0 if fields else DEFAULT_MAX_ITEMS)
        return slim_call_result(
            result, verbose=False, max_items=item_cap, max_chars=max_output_chars
        )

    return ApiCallOutput.model_validate(service_factory._run_tool_call(run))


def api_write(
    service: Annotated[
        str,
        Field(description="Service name or alias."),
    ],
    operation: Annotated[
        str,
        Field(description="Mutating or destructive SDK operation."),
    ],
    region: Annotated[
        str | None,
        Field(description="Region code or alias."),
    ] = None,
    parameters: Annotated[
        dict[str, object] | None,
        Field(description="Operation parameters."),
    ] = None,
    wait_for_completion: Annotated[
        bool,
        Field(description="Poll returned job_id until done."),
    ] = False,
    fields: Annotated[
        list[str] | None,
        Field(description="Keep only these keys, e.g. ['id','name'] or 'servers.name'."),
    ] = None,
    api_version: Annotated[
        str | None,
        Field(description="API version override."),
    ] = None,
) -> ApiCallOutput:
    """Execute a state-changing or destructive Huawei Cloud SDK operation."""

    def run() -> dict[str, object]:
        resolved_service = service_factory.get_resolved_sdk_service(
            service,
            api_version=api_version,
            region=service_factory.resolve_sdk_region(region, parameters, None),
        )
        result = resolved_service.call_operation(
            operation=operation,
            parameters=parameters,
            fields=fields,
        )
        if not wait_for_completion:
            return slim_call_result(result, verbose=False, max_items=DEFAULT_MAX_ITEMS)

        response_body = result.get("response") or {}
        job_id = response_body.get("job_id") or response_body.get("jobId")
        if not job_id:
            return slim_call_result(result, verbose=False, max_items=DEFAULT_MAX_ITEMS)

        waited = wait_for_service_value(
            resolved_service,
            operation="show_job"
            if "show_job" in resolved_service._operations()
            else "show_job_status",
            parameters={"job_id": job_id},
            response_path="response.status",
            expected_value="SUCCESS",
            timeout_seconds=1200,
        )
        return slim_call_result(waited, verbose=False, max_items=DEFAULT_MAX_ITEMS)

    return ApiCallOutput.model_validate(service_factory._run_tool_call(run))


def api_wait_condition(
    service: Annotated[
        str,
        Field(description="Service name or alias."),
    ],
    operation: Annotated[
        str,
        Field(description="Read-only operation to poll."),
    ],
    response_path: Annotated[
        str,
        Field(description="Dotted path (e.g. response.status)."),
    ],
    region: Annotated[
        str | None,
        Field(description="Region code or alias."),
    ] = None,
    expected_value: Annotated[
        object | None,
        Field(description="Target value (omit for truthy)."),
    ] = None,
    parameters: Annotated[
        dict[str, object] | None,
        Field(description="Polled operation parameters."),
    ] = None,
    timeout_seconds: Annotated[
        int,
        Field(description="Timeout in seconds.", ge=1, le=3600),
    ] = 1200,
) -> WaitConditionOutput:
    """Poll a read-only Huawei Cloud SDK operation until a condition matches."""

    def run() -> dict[str, object]:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be greater than zero")
        effective_interval = resolve_poll_interval(DEFAULT_POLL_INTERVAL_SECONDS)
        resolved_mode = "truthy" if expected_value is None else "equals"

        resolved_service = service_factory.get_resolved_sdk_service(
            service,
            region=service_factory.resolve_sdk_region(region, parameters, None),
        )
        svc_name, normalized_op, cls = _resolve_classification(
            service, operation, None, resolved_service
        )
        if cls.access_level != "read":
            raise ValueError(
                f"Operation '{svc_name}.{normalized_op}' is classified as {cls.access_level} "
                f"({cls.http_method}) and cannot be polled by api_wait_condition."
            )

        deadline = time.monotonic() + timeout_seconds
        attempts = 0
        last_result: dict[str, object] | None = None
        last_value: object | None = None
        last_error: str | None = None
        started_at = time.monotonic()

        while True:
            attempts += 1
            last_result = resolved_service.call_operation(
                operation=normalized_op,
                parameters=parameters,
            )
            try:
                last_value = extract_path_value(last_result, response_path)
                last_error = None
            except HelperToolError as exc:
                last_value = None
                last_error = str(exc)
            else:
                if wait_condition_matches(
                    last_value,
                    expected_value=expected_value,
                    match_mode=resolved_mode,
                ):
                    shown_value, truncations = compact_to_budget(last_value)
                    matched: dict[str, object] = {
                        "service": last_result["service"],
                        "operation": normalized_op,
                        "region": last_result.get("region"),
                        "response_path": response_path,
                        "matched": True,
                        "attempts": attempts,
                        "elapsed_seconds": round(time.monotonic() - started_at, 3),
                        "value": shown_value,
                    }
                    if truncations:
                        matched["truncated"] = {"lists": truncations}
                    return matched
                if str(last_value).upper() in {"FAIL", "FAILED", "ERROR"} and (
                    expected_value is None or str(last_value).upper() != str(expected_value).upper()
                ):
                    raise HelperToolError(
                        f"Operation {svc_name}.{normalized_op} entered terminal failure state: {last_value!r}"
                    )

            if time.monotonic() >= deadline:
                detail = last_error or f"last value: {last_value!r}"
                raise HelperToolError(
                    f"Timed out waiting for {svc_name}.{normalized_op} {response_path}; {detail}"
                )
            sleep_before_next_poll(deadline, effective_interval)

    return WaitConditionOutput.model_validate(service_factory._run_tool_call(run))


def register_api_tools(registry: ToolRegistry) -> None:
    registry.tool(
        "api",
        name="api_list_services",
        title="List Cloud Services",
        annotations=_RO_LOCAL,
    )(api_list_services)
    registry.tool(
        "api",
        name="api_list_operations",
        title="List Service Operations",
        annotations=_RO_LOCAL,
    )(api_list_operations)
    registry.tool(
        "api",
        name="api_describe_operation",
        title="Describe API Operation",
        annotations=_RO_LOCAL,
    )(api_describe_operation)
    registry.tool(
        "api",
        name="api_read",
        title="Call Read-Only API",
        annotations=_RO_CLOUD,
    )(api_read)
    registry.tool(
        "api",
        name="api_write",
        title="Call Mutating API",
        annotations=_DESTRUCTIVE_CLOUD,
    )(api_write)
    registry.tool(
        "api",
        name="api_wait_condition",
        title="Wait for Cloud Condition",
        annotations=_RO_CLOUD,
    )(api_wait_condition)
