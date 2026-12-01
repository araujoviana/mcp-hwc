from __future__ import annotations

from typing import TYPE_CHECKING

from mcp_hwc.core import service_factory
from mcp_hwc.workflows.swr_workflow import upload_swr_image

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP


def swr_upload_image(
    source_image: str,
    namespace: str,
    repository: str,
    tag: str = "latest",
    registry: str | None = None,
    container_cli: str | None = None,
    create_namespace: bool = True,
    create_repo: bool = True,
    repo_is_public: bool = False,
    repo_category: str = "other",
    repo_description: str | None = None,
    region: str | None = None,
    project_id: str | None = None,
    endpoint: str | None = None,
    api_version: str | None = None,
) -> dict[str, object]:
    """Create SWR auth, optionally create namespace or repo, and push a local image."""
    return service_factory._run_tool_call(
        lambda: upload_swr_image(
            service_factory.get_resolved_sdk_service(
                "swr",
                api_version=api_version,
                region=region,
                project_id=project_id,
                endpoint=endpoint,
            ),
            source_image=source_image,
            namespace=namespace,
            repository=repository,
            tag=tag,
            registry=registry,
            container_cli=container_cli,
            create_namespace=create_namespace,
            create_repo=create_repo,
            repo_is_public=repo_is_public,
            repo_category=repo_category,
            repo_description=repo_description,
            region=region,
        )
    )


def register_containers_tools(mcp: FastMCP) -> None:
    mcp.tool()(swr_upload_image)
