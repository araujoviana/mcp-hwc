from __future__ import annotations

from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from mcp_hwc.core import service_factory
from mcp_hwc.core.tool_registry import ToolRegistry
from mcp_hwc.schemas.outputs import FunctionDeployOutput
from mcp_hwc.utils.local_artifacts import package_functiongraph_source

_DESTRUCTIVE_IDEMPOTENT_CLOUD = ToolAnnotations(
    readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=True
)


def functiongraph_deploy_function(
    source_path: Annotated[
        str,
        Field(description="Local source file, directory, .zip, or .jar path."),
    ],
    region: Annotated[
        str | None,
        Field(description="Region code or alias (e.g. sa-brazil-1)."),
    ] = None,
    function_urn: Annotated[
        str | None,
        Field(description="Existing function URN to update code only."),
    ] = None,
    func_name: Annotated[
        str | None,
        Field(description="Function name (required when creating a new function)."),
    ] = None,
    runtime: Annotated[
        str | None,
        Field(description="Runtime (e.g. Python3.9, Node.js18.15; required for new function)."),
    ] = None,
    handler: Annotated[
        str | None,
        Field(description="Entrypoint handler (e.g. index.handler; required for new function)."),
    ] = None,
    timeout: Annotated[int, Field(description="Execution timeout in seconds.", ge=3)] = 30,
    memory_size: Annotated[int, Field(description="Memory allocation in MB.", ge=128)] = 128,
    xrole: Annotated[str | None, Field(description="Optional IAM agency name.")] = None,
    enable_lts_log: Annotated[
        bool,
        Field(description="Enable LTS logging for the function (default false)."),
    ] = False,
) -> FunctionDeployOutput:
    """Package local code as zip and create or update a FunctionGraph function."""

    def deploy() -> dict[str, object]:
        packaged_code = package_functiongraph_source(source_path)
        service = service_factory.get_resolved_sdk_service("functiongraph", region=region)

        if function_urn:
            body: dict[str, object] = {
                "code_type": packaged_code["code_type"],
                "code_filename": packaged_code["code_filename"],
                "func_code": packaged_code["func_code"],
            }
            result = service.call_operation(
                "update_function_code",
                {"function_urn": function_urn, "body": body},
            )
        else:
            if not func_name or not runtime or not handler:
                raise ValueError(
                    "func_name, runtime, and handler are required when creating a new FunctionGraph function"
                )
            body = {
                "func_name": func_name,
                "package": "default",
                "runtime": runtime,
                "timeout": timeout,
                "handler": handler,
                "memory_size": memory_size,
                "code_type": packaged_code["code_type"],
                "code_filename": packaged_code["code_filename"],
                "func_code": packaged_code["func_code"],
                "enable_lts_log": enable_lts_log,
            }
            if xrole:
                body["xrole"] = xrole
            result = service.call_operation("create_function", {"body": body})

        result["source_path"] = packaged_code["source_path"]
        result["code_filename"] = packaged_code["code_filename"]
        result["archive_size_bytes"] = packaged_code["archive_size_bytes"]
        return result

    return FunctionDeployOutput.model_validate(service_factory._run_tool_call(deploy))


def register_serverless_tools(registry: ToolRegistry) -> None:
    registry.tool(
        "serverless",
        name="functiongraph_deploy_function",
        title="Deploy FunctionGraph",
        annotations=_DESTRUCTIVE_IDEMPOTENT_CLOUD,
    )(functiongraph_deploy_function)
