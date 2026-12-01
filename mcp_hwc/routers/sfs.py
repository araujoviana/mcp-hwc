from __future__ import annotations

from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from mcp_hwc.core import service_factory
from mcp_hwc.core.tool_registry import ToolRegistry
from mcp_hwc.schemas.outputs import SfsShareOutput
from mcp_hwc.workflows.sfs import create_accessible_share

_WRITE_CLOUD = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True
)


def sfs_create_share(
    region: Annotated[str, Field(description="Region code or alias (e.g. sa-brazil-1).")],
    client_cidr: Annotated[str, Field(description="CIDR allowed to SSH-mount the share.")],
    share_name: Annotated[str | None, Field(description="Optional SFS Turbo share name.")] = None,
    size_gb: Annotated[int, Field(description="Share capacity in GiB.", ge=500)] = 500,
    share_type: Annotated[str, Field(description="SFS Turbo tier (e.g. STANDARD).")] = "STANDARD",
    vpc_id: Annotated[str | None, Field(description="Existing VPC ID.")] = None,
    subnet_id: Annotated[str | None, Field(description="Existing subnet ID.")] = None,
    availability_zone: Annotated[str | None, Field(description="Availability zone.")] = None,
    mount_path: Annotated[str, Field(description="Mount path inside access VM.")] = "/mnt/sfs",
) -> SfsShareOutput:
    """Provision an SFS Turbo share plus an access VM and mount it (never returns passwords)."""
    result = service_factory._run_tool_call(
        lambda: create_accessible_share(
            service_factory=service_factory.get_resolved_sdk_service,
            ssh_service=service_factory.get_ssh_service(),
            region=region,
            client_cidr=client_cidr,
            share_name=share_name,
            size_gb=size_gb,
            share_type=share_type,
            vpc_id=vpc_id,
            subnet_id=subnet_id,
            availability_zone=availability_zone,
            return_password=False,
            mount_path=mount_path,
        )
    )
    return SfsShareOutput.model_validate(result)


def register_sfs_tools(registry: ToolRegistry) -> None:
    registry.tool(
        "sfs",
        name="sfs_create_share",
        title="Create SFS Turbo Share",
        annotations=_WRITE_CLOUD,
    )(sfs_create_share)
