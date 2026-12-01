from __future__ import annotations

import os
import time
from typing import TYPE_CHECKING

from mcp_hwc.core import service_factory
from mcp_hwc.core.defaults import resolve_service_defaults
from mcp_hwc.core.errors import HelperToolError
from mcp_hwc.core.response_compaction import DEFAULT_MAX_ITEMS, slim_call_result
from mcp_hwc.core.sdk_service import (
    SERVICE_SPECS,
    list_supported_services,
    summarize_service_capabilities,
)
from mcp_hwc.utils.polling import (
    DEFAULT_POLL_INTERVAL_SECONDS,
    extract_path_value,
    resolve_poll_interval,
    sleep_before_next_poll,
    wait_condition_matches,
    wait_for_service_value,
)

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP

_GENERATED_SERVICE_TOOL_ENV = "MCP_HWC_ENABLE_SERVICE_TOOLS"


def _generated_service_tool_enabled(service_name: str) -> bool:
    configured = os.getenv(_GENERATED_SERVICE_TOOL_ENV, "").strip().lower()
    if not configured:
        return False
    if configured in {"*", "all"}:
        return True
    enabled = {item.strip().lower() for item in configured.split(",") if item.strip()}
    return service_name in enabled


def _list_supported_services_for_mcp(query: str | None = None) -> dict[str, object]:
    result = list_supported_services(query=query)
    for service in result.get("services", []):
        if not isinstance(service, dict):
            continue
        service_name = service.get("service")
        if isinstance(service_name, str) and not _generated_service_tool_enabled(service_name):
            service["service_tools"] = []
        if service_name == "ecs":
            service["workflow_tools"] = ["ecs_create_vm"]
        if not query:
            service.pop("implementation", None)
            service.pop("sdk_package_root", None)
    result["tooling_notes"] = [
        "Generic SDK tools available for every service: huaweicloud_list_operations, huaweicloud_describe_operation, huaweicloud_call_operation.",
        "Generated per-service SDK tools are hidden from the MCP catalog by default to save tokens.",
        f"Set {_GENERATED_SERVICE_TOOL_ENV}=all or a comma-separated service allowlist to expose them.",
        "Prefer workflow_tools when present; use generic_sdk_tools for uncommon operations.",
    ]
    return result


def huaweicloud_list_services(query: str | None = None) -> dict[str, object]:
    """List supported Huawei Cloud services, aliases, API versions, and provisioning hints."""
    return service_factory._run_tool_call(lambda: _list_supported_services_for_mcp(query=query))


def huaweicloud_summarize_capabilities(
    service_name: str,
    focus: str | None = None,
    api_version: str | None = None,
) -> dict[str, object]:
    """Summarize the SDK capabilities of a supported Huawei Cloud service."""
    return service_factory._run_tool_call(
        lambda: summarize_service_capabilities(
            service_name=service_name,
            api_version=api_version,
            focus=focus,
        )
    )


def huaweicloud_resolve_defaults(
    service_name: str,
    region: str | None = None,
    intent: str = "small",
    exposure: str = "auto",
) -> dict[str, object]:
    """Resolve least-input provisioning defaults for a supported Huawei Cloud service."""
    return service_factory._run_tool_call(
        lambda: resolve_service_defaults(
            service_name,
            region=region,
            intent=intent,
            exposure=exposure,
        )
    )


def huaweicloud_list_operations(
    service_name: str,
    query: str | None = None,
    limit: int = 100,
    offset: int = 0,
    api_version: str | None = None,
) -> dict[str, object]:
    """List SDK operations for any supported Huawei Cloud service or alias."""
    return service_factory._run_tool_call(
        lambda: service_factory.get_resolved_sdk_service(
            service_name,
            api_version=api_version,
        ).list_operations(
            query=query,
            limit=limit,
            offset=offset,
        )
    )


def huaweicloud_describe_operation(
    service_name: str,
    operation: str,
    api_version: str | None = None,
    max_depth: int = 4,
    dense_only: bool = True,
) -> dict[str, object]:
    """Describe the request schema for any supported Huawei Cloud service operation.

    By default returns only the compact `dense_signature` TypeScript interface (fully
    expanded regardless of `max_depth`). Set `dense_only=False` to also include the raw
    nested `request_schema` AST and `request_template`, whose size `max_depth` bounds
    (useful for debugging or programmatic consumption)."""
    return service_factory._run_tool_call(
        lambda: service_factory.get_resolved_sdk_service(
            service_name,
            api_version=api_version,
        ).describe_operation(
            operation=operation,
            max_depth=max_depth,
            dense_only=dense_only,
        )
    )


def huaweicloud_call_operation(
    service_name: str,
    operation: str,
    parameters: dict[str, object] | None = None,
    region: str | None = None,
    project_id: str | None = None,
    domain_id: str | None = None,
    endpoint: str | None = None,
    api_version: str | None = None,
    wait_for_completion: bool = False,
    timeout_seconds: int = 1200,
    fields: list[str] | None = None,
    verbose: bool = False,
    max_items: int = DEFAULT_MAX_ITEMS,
) -> dict[str, object]:
    """Execute any supported Huawei Cloud SDK operation using a service name or alias.

    Pass `fields` (e.g. ["id", "name", "status"]) to project the response down to just
    those keys, cutting response size for large list/show operations.
    By default the result is slimmed: envelope metadata is dropped, null/empty values are
    stripped, and lists are capped at `max_items` (0 = no cap) with a `_truncated` hint.
    Pass `verbose=True` for the full unmodified result."""

    def call_and_maybe_wait() -> dict[str, object]:
        resolved_service = service_factory.get_resolved_sdk_service(
            service_name,
            api_version=api_version,
            region=service_factory.resolve_sdk_region(region, parameters, endpoint),
            project_id=project_id,
            domain_id=domain_id,
            endpoint=endpoint,
        )
        result = resolved_service.call_operation(
            operation=operation,
            parameters=parameters,
            fields=fields,
        )

        if not wait_for_completion:
            return slim_call_result(result, verbose=verbose, max_items=max_items)

        response_body = result.get("response") or {}
        job_id = response_body.get("job_id") or response_body.get("jobId")

        if not job_id:
            return slim_call_result(result, verbose=verbose, max_items=max_items)

        return wait_for_service_value(
            resolved_service,
            operation="show_job"
            if "show_job" in resolved_service._operations()
            else "show_job_status",
            parameters={"job_id": job_id},
            response_path="response.status",
            expected_value="SUCCESS",
            timeout_seconds=timeout_seconds,
        )

    return service_factory._run_tool_call(call_and_maybe_wait)


def huaweicloud_wait_for_condition(
    service_name: str,
    operation: str,
    response_path: str,
    expected_value: object | None = None,
    match_mode: str | None = None,
    parameters: dict[str, object] | None = None,
    region: str | None = None,
    project_id: str | None = None,
    domain_id: str | None = None,
    endpoint: str | None = None,
    api_version: str | None = None,
    timeout_seconds: int = 1200,
    interval_seconds: int = DEFAULT_POLL_INTERVAL_SECONDS,
) -> dict[str, object]:
    """Poll a Huawei Cloud SDK operation until a response field matches a condition."""

    def wait_for_condition() -> dict[str, object]:
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be greater than zero")
        effective_interval = resolve_poll_interval(interval_seconds)

        resolved_mode = match_mode or ("truthy" if expected_value is None else "equals")
        resolved_service = service_factory.get_resolved_sdk_service(
            service_name,
            api_version=api_version,
            region=service_factory.resolve_sdk_region(region, parameters, endpoint),
            project_id=project_id,
            domain_id=domain_id,
            endpoint=endpoint,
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
                operation=operation,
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
                    return {
                        "service": last_result["service"],
                        "operation": operation,
                        "region": last_result["region"],
                        "endpoint": last_result["endpoint"],
                        "response_path": response_path,
                        "match_mode": resolved_mode,
                        "expected_value": expected_value,
                        "matched": True,
                        "attempts": attempts,
                        "elapsed_seconds": round(time.monotonic() - started_at, 3),
                        "value": last_value,
                        "last_result": last_result,
                    }

            if time.monotonic() >= deadline:
                detail = last_error or f"last value: {last_value!r}"
                raise HelperToolError(
                    f"Timed out waiting for {service_name}.{operation} {response_path} with match_mode={resolved_mode}; {detail}"
                )
            sleep_before_next_poll(deadline, effective_interval)

    return service_factory._run_tool_call(wait_for_condition)


def make_generated_sdk_tools(service_name: str) -> tuple[object, object, object]:
    """Build the temporary per-service SDK tools on demand (Stage 2 compat only)."""

    def list_operations(
        query: str | None = None,
        limit: int = 100,
        offset: int = 0,
        api_version: str | None = None,
    ) -> dict[str, object]:
        return service_factory._run_tool_call(
            lambda: service_factory.get_sdk_service(
                service_name, api_version=api_version
            ).list_operations(
                query=query,
                limit=limit,
                offset=offset,
            )
        )

    def describe_operation(
        operation: str,
        api_version: str | None = None,
        max_depth: int = 4,
        dense_only: bool = True,
    ) -> dict[str, object]:
        return service_factory._run_tool_call(
            lambda: service_factory.get_sdk_service(
                service_name, api_version=api_version
            ).describe_operation(
                operation=operation,
                max_depth=max_depth,
                dense_only=dense_only,
            )
        )

    def call_operation(
        operation: str,
        parameters: dict[str, object] | None = None,
        region: str | None = None,
        project_id: str | None = None,
        domain_id: str | None = None,
        endpoint: str | None = None,
        api_version: str | None = None,
        fields: list[str] | None = None,
        verbose: bool = False,
        max_items: int = DEFAULT_MAX_ITEMS,
    ) -> dict[str, object]:
        return service_factory._run_tool_call(
            lambda: slim_call_result(
                service_factory.get_sdk_service(
                    service_name,
                    region=service_factory.resolve_sdk_region(region, parameters, endpoint),
                    project_id=project_id,
                    domain_id=domain_id,
                    endpoint=endpoint,
                    api_version=api_version,
                ).call_operation(
                    operation=operation,
                    parameters=parameters,
                    fields=fields,
                ),
                verbose=verbose,
                max_items=max_items,
            )
        )

    list_operations.__name__ = f"{service_name}_list_operations"
    describe_operation.__name__ = f"{service_name}_describe_operation"
    call_operation.__name__ = f"{service_name}_call_operation"
    return list_operations, describe_operation, call_operation


def register_generated_sdk_tools(mcp: FastMCP) -> None:
    for service_name, spec in SERVICE_SPECS.items():
        if not _generated_service_tool_enabled(service_name):
            continue
        list_op, describe_op, call_op = make_generated_sdk_tools(service_name)
        mcp.tool(
            name=f"{service_name}_list_operations",
            description=f"List {spec.display_name} operations exposed by the Huawei Cloud Python SDK.",
        )(list_op)
        mcp.tool(
            name=f"{service_name}_describe_operation",
            description=f"Describe the request schema for a {spec.display_name} operation.",
        )(describe_op)
        mcp.tool(
            name=f"{service_name}_call_operation",
            description=(
                f"Execute any {spec.display_name} SDK operation with a structured request payload. "
                "Use `api_version` when the service publishes multiple SDK surfaces."
            ),
        )(call_op)


def register_api_tools(mcp: FastMCP) -> None:
    mcp.tool()(huaweicloud_list_services)
    mcp.tool()(huaweicloud_summarize_capabilities)
    mcp.tool()(huaweicloud_resolve_defaults)
    mcp.tool()(huaweicloud_list_operations)
    mcp.tool()(huaweicloud_describe_operation)
    mcp.tool()(huaweicloud_call_operation)
    mcp.tool()(huaweicloud_wait_for_condition)
    register_generated_sdk_tools(mcp)
