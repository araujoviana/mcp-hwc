from __future__ import annotations

import argparse
import json
import os
import sys

from mcp.server.mcpserver import MCPServer

from mcp_hwc.core.defaults import _SERVICE_DEFAULTS, resolve_service_defaults
from mcp_hwc.core.tool_registry import ToolRegistry, parse_read_only_flag, parse_toolsets
from mcp_hwc.routers.api import register_api_tools
from mcp_hwc.routers.compute import register_compute_tools
from mcp_hwc.routers.containers import register_containers_tools
from mcp_hwc.routers.k8s import register_k8s_tools
from mcp_hwc.routers.mrs import register_mrs_tools
from mcp_hwc.routers.obs import register_obs_tools
from mcp_hwc.routers.observability import register_observability_tools
from mcp_hwc.routers.pricing import register_pricing_tools
from mcp_hwc.routers.profiles import register_profile_tools
from mcp_hwc.routers.serverless import register_serverless_tools
from mcp_hwc.routers.sfs import register_sfs_tools
from mcp_hwc.routers.ssh import register_ssh_tools

_MCP_INSTRUCTIONS = (
    "Manage Huawei Cloud safely with minimal inputs. Prefer dedicated workflow tools "
    "(`ecs_create_vm`, `ecs_list_flavors`, `obs_*`, `lts_query_logs`) when available, "
    "and use `api_list_operations` -> `api_describe_operation` -> `api_read` / `api_write` "
    "for any of the 194 supported Huawei Cloud SDK services. Read `hwc://defaults/{service}` "
    "resources when you need curated safe defaults for vague provisioning requests.\n\n"
    "Before provisioning billed resources (EIPs, VMs, databases, storage), changing network "
    "exposure (such as opening SSH CIDRs), or running destructive operations, confirm cost, "
    "exposure, or deletion impact with the user when it is ambiguous or unrequested.\n\n"
    "Use `api_read` for read-only operations and `api_write` for state changes. "
    "Optional toolsets (`kubernetes`, `containers`, `serverless`, `bigdata`, `pricing`, "
    "`sfs`, `ssh`) can be enabled via `MCP_HWC_TOOLSETS` or `--toolsets`. "
    "Set `MCP_HWC_READ_ONLY=1` or `--read-only` to expose read-only tools only."
)


def build_tool_registry(*, read_only: bool = False) -> ToolRegistry:
    registry = ToolRegistry()
    register_profile_tools(registry)
    register_api_tools(registry)
    register_compute_tools(registry)
    register_obs_tools(registry)
    register_observability_tools(registry, read_only=read_only)
    register_k8s_tools(registry)
    register_containers_tools(registry)
    register_serverless_tools(registry)
    register_mrs_tools(registry)
    register_pricing_tools(registry)
    register_sfs_tools(registry)
    register_ssh_tools(registry)
    return registry


def create_server(
    *,
    toolsets: str | None = None,
    read_only: bool | None = None,
) -> MCPServer:
    """Create and configure the Huawei Cloud MCP server instance."""
    enabled_toolsets = parse_toolsets(
        toolsets if toolsets is not None else os.getenv("MCP_HWC_TOOLSETS")
    )
    is_read_only = (
        read_only if read_only is not None else parse_read_only_flag(os.getenv("MCP_HWC_READ_ONLY"))
    )

    server = MCPServer("huawei-cloud", instructions=_MCP_INSTRUCTIONS)
    registry = build_tool_registry(read_only=is_read_only)
    registry.apply_to(server, enabled_toolsets=enabled_toolsets, read_only=is_read_only)

    @server.resource(
        "hwc://defaults",
        name="defaults-index",
        description="List Huawei Cloud services with curated safe defaults.",
        mime_type="application/json",
    )
    def list_defaults_resource() -> str:
        return json.dumps(
            {
                "services": sorted(_SERVICE_DEFAULTS),
                "uri_template": "hwc://defaults/{service}",
            },
            indent=2,
        )

    @server.resource(
        "hwc://defaults/{service}",
        name="service-defaults",
        description="Curated safe least-input defaults for a Huawei Cloud service.",
        mime_type="application/json",
    )
    def get_service_defaults_resource(service: str) -> str:
        return json.dumps(resolve_service_defaults(service, exposure="private"), indent=2)

    return server


mcp = create_server()


def generate_config() -> None:
    python_path = sys.executable
    config = {"mcpServers": {"huawei-cloud": {"command": python_path, "args": ["-m", "mcp_hwc"]}}}
    print(json.dumps(config, indent=2))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Huawei Cloud MCP Server")
    parser.add_argument(
        "--generate-config", action="store_true", help="Generate MCP client configuration"
    )
    parser.add_argument(
        "--toolsets",
        default=None,
        help="Comma-separated toolsets to expose (overrides MCP_HWC_TOOLSETS).",
    )
    parser.add_argument(
        "--read-only",
        action="store_true",
        default=None,
        help="Expose only read-only tools (overrides MCP_HWC_READ_ONLY).",
    )
    args, _unknown = parser.parse_known_args(argv)

    if args.generate_config:
        generate_config()
        return

    server = (
        mcp
        if args.toolsets is None and args.read_only is None
        else create_server(toolsets=args.toolsets, read_only=args.read_only)
    )
    server.run(transport="stdio")
