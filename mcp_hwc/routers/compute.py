from __future__ import annotations

import re
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from mcp_hwc.cloud_services.compute import list_compatible_ecs_flavors
from mcp_hwc.core import service_factory
from mcp_hwc.core.tool_registry import ToolRegistry
from mcp_hwc.schemas.outputs import FlavorListOutput, VmCreateOutput
from mcp_hwc.workflows.ecs import create_ecs_vm

_RO_CLOUD = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True
)
_WRITE_CREATE_CLOUD = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True
)

_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def _without_duplicate_id(flavors: list[dict[str, object]]) -> list[dict[str, object]]:
    """Huawei flavor ids equal their names; keep ``id`` only when it carries new information."""
    return [
        {k: v for k, v in flavor.items() if not (k == "id" and v == flavor.get("name"))}
        for flavor in flavors
    ]


def ecs_list_flavors(
    region: Annotated[
        str,
        Field(description="Region code or alias."),
    ],
    min_cpu: Annotated[
        int | None,
        Field(description="Minimum vCPUs.", ge=1),
    ] = None,
    min_ram_gb: Annotated[
        int | None,
        Field(description="Minimum RAM (GiB).", ge=1),
    ] = None,
    eni_required: Annotated[
        bool,
        Field(description="Require ENI support."),
    ] = False,
    availability_zone: Annotated[
        str | None,
        Field(description="Filter by AZ."),
    ] = None,
    limit: Annotated[
        int,
        Field(description="Max results (1-100).", ge=1, le=100),
    ] = 25,
) -> FlavorListOutput:
    """List compatible ECS instance flavors filtered by CPU, RAM, ENI, and AZ."""
    result = service_factory._run_tool_call(
        lambda: {
            "region": region,
            "flavors": _without_duplicate_id(
                list_compatible_ecs_flavors(
                    service_factory.get_sdk_service("ecs", region=region),
                    min_cpu=min_cpu,
                    min_ram_gb=min_ram_gb,
                    eni_required=eni_required,
                    az=availability_zone,
                    limit=limit,
                )
            ),
        }
    )
    return FlavorListOutput.model_validate(result)


def ecs_create_vm(
    region: Annotated[
        str,
        Field(description="Region code or alias."),
    ],
    name: Annotated[
        str | None,
        Field(description="VM name (auto-generated if omitted)."),
    ] = None,
    flavor: Annotated[
        str | None,
        Field(description="Flavor ID or hint (e.g. c6.large.2)."),
    ] = None,
    image: Annotated[
        str | None,
        Field(description="Image UUID or OS hint."),
    ] = "Ubuntu",
    public_access: Annotated[
        bool,
        Field(description="Attach billed public EIP (default false)."),
    ] = False,
    ssh_cidr: Annotated[
        str | None,
        Field(description="Explicit CIDR for TCP/22 (never auto 0.0.0.0/0)."),
    ] = None,
    vpc_id: Annotated[
        str | None,
        Field(description="Existing VPC ID."),
    ] = None,
    subnet_id: Annotated[
        str | None,
        Field(description="Existing subnet ID."),
    ] = None,
    security_group_id: Annotated[
        str | None,
        Field(description="Existing security group ID."),
    ] = None,
    root_volume_size_gb: Annotated[
        int,
        Field(description="Root GPSSD size (GiB).", ge=40),
    ] = 40,
    wait: Annotated[
        bool,
        Field(description="Wait until ACTIVE and return IPs."),
    ] = False,
) -> VmCreateOutput:
    """Provision an ECS VM with safe defaults (private by default, no auto 0.0.0.0/0 SSH)."""
    flavor_id = flavor if flavor and "." in flavor and " " not in flavor else None
    flavor_hint = None if flavor_id else flavor

    image_id = image if image and _UUID_RE.match(image.strip()) else None
    image_hint = None if image_id else image

    result = service_factory._run_tool_call(
        lambda: create_ecs_vm(
            service_factory=service_factory.get_resolved_sdk_service,
            region=region,
            name=name,
            public_access=public_access,
            ssh_cidr=ssh_cidr,
            return_password=False,
            vpc_id=vpc_id,
            subnet_id=subnet_id,
            security_group_id=security_group_id,
            image_id=image_id,
            image_hint=image_hint,
            flavor_id=flavor_id,
            flavor_hint=flavor_hint,
            root_volume_size_gb=root_volume_size_gb,
            wait=wait,
        )
    )
    return VmCreateOutput.model_validate(result)


def register_compute_tools(registry: ToolRegistry) -> None:
    registry.tool(
        "compute",
        name="ecs_list_flavors",
        title="List ECS Flavors",
        annotations=_RO_CLOUD,
    )(ecs_list_flavors)
    registry.tool(
        "compute",
        name="ecs_create_vm",
        title="Create ECS VM",
        annotations=_WRITE_CREATE_CLOUD,
    )(ecs_create_vm)
