from __future__ import annotations

from typing import TYPE_CHECKING

from mcp_hwc.core import service_factory
from mcp_hwc.workflows.sfs import create_accessible_share

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP


def sfs_create_accessible_share(
    region: str,
    client_cidr: str,
    share_name: str | None = None,
    size_gb: int = 500,
    share_type: str = "STANDARD",
    vpc_id: str | None = None,
    subnet_id: str | None = None,
    availability_zone: str | None = None,
    access_vm_name: str | None = None,
    access_vm_password: str | None = None,
    mount_path: str = "/mnt/sfs-demo",
) -> dict[str, object]:
    """Create an SFS share plus a public access VM, mount it, and return proof."""
    return service_factory._run_tool_call(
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
            access_vm_name=access_vm_name,
            access_vm_password=access_vm_password,
            mount_path=mount_path,
        )
    )


def register_sfs_tools(mcp: FastMCP) -> None:
    mcp.tool()(sfs_create_accessible_share)
