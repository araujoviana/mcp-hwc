from __future__ import annotations

from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from mcp_hwc.core import service_factory
from mcp_hwc.core.tool_registry import ToolRegistry
from mcp_hwc.schemas.outputs import SwrPushOutput
from mcp_hwc.workflows.swr_workflow import upload_swr_image

_WRITE_IDEMPOTENT_CLOUD = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True
)


def swr_push_image(
    source_image: Annotated[str, Field(description="Local OCI image tag (e.g. my-app:v1).")],
    namespace: Annotated[str, Field(description="Target SWR organization/namespace.")],
    repository: Annotated[str, Field(description="Target SWR repository name.")],
    tag: Annotated[str, Field(description="Image tag to push.")] = "latest",
    region: Annotated[
        str | None,
        Field(description="Region code or alias (e.g. sa-brazil-1, santiago)."),
    ] = None,
    create_namespace: Annotated[
        bool,
        Field(description="Create SWR namespace if missing."),
    ] = True,
    create_repo: Annotated[
        bool,
        Field(description="Create SWR repository if missing."),
    ] = True,
    repo_is_public: Annotated[
        bool,
        Field(description="Make newly created repository public (default private)."),
    ] = False,
) -> SwrPushOutput:
    """Push a local OCI container image to Huawei Cloud SWR."""
    result = service_factory._run_tool_call(
        lambda: upload_swr_image(
            service_factory.get_resolved_sdk_service("swr", region=region),
            source_image=source_image,
            namespace=namespace,
            repository=repository,
            tag=tag,
            create_namespace=create_namespace,
            create_repo=create_repo,
            repo_is_public=repo_is_public,
            region=region,
        )
    )
    return SwrPushOutput.model_validate(result)


def register_containers_tools(registry: ToolRegistry) -> None:
    registry.tool(
        "containers",
        name="swr_push_image",
        title="Push Image to SWR",
        annotations=_WRITE_IDEMPOTENT_CLOUD,
    )(swr_push_image)
