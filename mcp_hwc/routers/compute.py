from __future__ import annotations

from typing import TYPE_CHECKING

from mcp_hwc.cloud_services.compute import (
    list_compatible_ecs_flavors,
)
from mcp_hwc.core import service_factory
from mcp_hwc.workflows.ecs import create_ecs_vm

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP


def ecs_list_compatible_flavors(
    region: str,
    min_cpu: int | None = None,
    min_ram_gb: int | None = None,
    eni_required: bool = False,
    availability_zone: str | None = None,
    limit: int = 25,
    project_id: str | None = None,
    endpoint: str | None = None,
) -> dict[str, object]:
    """List ECS flavors filtered by CPU, RAM, ENI support, and availability zone."""
    return service_factory._run_tool_call(
        lambda: {
            "region": region,
            "flavors": list_compatible_ecs_flavors(
                service_factory.get_sdk_service(
                    "ecs",
                    region=region,
                    project_id=project_id,
                    endpoint=endpoint,
                ),
                min_cpu=min_cpu,
                min_ram_gb=min_ram_gb,
                eni_required=eni_required,
                az=availability_zone,
                limit=limit,
            ),
        }
    )


def ecs_create_vm(
    region: str,
    name: str | None = None,
    public_access: bool = True,
    ssh_cidr: str | None = None,
    admin_password: str | None = None,
    return_password: bool = False,
    vpc_id: str | None = None,
    subnet_id: str | None = None,
    security_group_id: str | None = None,
    image_id: str | None = None,
    image_hint: str | None = "Ubuntu",
    flavor_id: str | None = None,
    flavor_hint: str | None = None,
    availability_zone: str | None = None,
    root_volume_type: str = "GPSSD",
    root_volume_size_gb: int = 40,
    bandwidth_size_mbit: int = 5,
    wait: bool = False,
) -> dict[str, object]:
    """Create a small ECS VM from minimal input and hide routine SDK payload details.

    To SSH in later, pass admin_password (and reuse it as password for ssh_*) or
    return_password=true; otherwise the generated password is discarded.
    """
    return service_factory._run_tool_call(
        lambda: create_ecs_vm(
            service_factory=service_factory.get_resolved_sdk_service,
            region=region,
            name=name,
            public_access=public_access,
            ssh_cidr=ssh_cidr,
            admin_password=admin_password,
            return_password=return_password,
            vpc_id=vpc_id,
            subnet_id=subnet_id,
            security_group_id=security_group_id,
            image_id=image_id,
            image_hint=image_hint,
            flavor_id=flavor_id,
            flavor_hint=flavor_hint,
            availability_zone=availability_zone,
            root_volume_type=root_volume_type,
            root_volume_size_gb=root_volume_size_gb,
            bandwidth_size_mbit=bandwidth_size_mbit,
            wait=wait,
        )
    )


def register_compute_tools(mcp: FastMCP) -> None:
    mcp.tool()(ecs_list_compatible_flavors)
    mcp.tool()(ecs_create_vm)
