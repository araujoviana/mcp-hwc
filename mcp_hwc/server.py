from __future__ import annotations

import argparse
import json
import sys

from mcp.server.fastmcp import FastMCP

from mcp_hwc.routers.api import register_api_tools
from mcp_hwc.routers.compute import register_compute_tools
from mcp_hwc.routers.containers import register_containers_tools
from mcp_hwc.routers.database import register_database_tools
from mcp_hwc.routers.k8s import register_k8s_tools
from mcp_hwc.routers.mrs import register_mrs_tools
from mcp_hwc.routers.obs import register_obs_tools
from mcp_hwc.routers.observability import register_observability_tools
from mcp_hwc.routers.pricing import register_pricing_tools
from mcp_hwc.routers.profiles import register_profile_tools
from mcp_hwc.routers.serverless import register_serverless_tools
from mcp_hwc.routers.sfs import register_sfs_tools
from mcp_hwc.routers.ssh import register_ssh_tools

_GENERATED_SERVICE_TOOL_ENV = "MCP_HWC_ENABLE_SERVICE_TOOLS"
_MCP_INSTRUCTIONS = (
    "Ask for as little as possible. When the user asks to create or configure a "
    "Huawei Cloud service, infer and create prerequisites automatically, reuse "
    "existing resources when safe, and only ask follow-up questions when the "
    "missing choice materially changes region, security, cost, deletion risk, or "
    "required secrets.\n\n"
    "Default to end-to-end provisioning instead of stopping at schema discovery. "
    "That includes VPCs, subnets, security groups, routes, images, node pools, "
    "public access, load balancers, storage, backups, and KMS resources when the "
    "requested service depends on them.\n\n"
    "Prefer direct workflow tools over raw SDK calls: `ecs_create_vm` for compute, "
    "`sfs_create_accessible_share` for shared storage, `swr_upload_image` for containers, "
    "`functiongraph_deploy_code` for serverless, `cce_get_kubeconfig` + `k8s_*`/`helm_*` for Kubernetes, "
    "`obs_*` for object storage, `lts_query_logs` for observability, and `ssh_*` for post-provisioning. "
    "Use raw SDK tools only for uncommon operations or when a workflow helper cannot express the request.\n\n"
    "The default MCP catalog hides generated per-service SDK tools to save context. "
    f"Set `{_GENERATED_SERVICE_TOOL_ENV}=all` or a comma-separated service allowlist to expose them. "
    "Generic `huaweicloud_*` SDK tools remain available.\n\n"
    "Use `huaweicloud_list_services` to discover supported services and aliases, "
    "`huaweicloud_summarize_capabilities` to inspect service capabilities, "
    "`huaweicloud_resolve_defaults` for least-input profiles, and generic `huaweicloud_*` tools "
    "(`list_operations`, `describe_operation`, `call_operation`) for direct SDK access."
)


def create_server() -> FastMCP:
    """Create and configure the Huawei Cloud MCP server instance."""
    server = FastMCP("huawei-cloud", instructions=_MCP_INSTRUCTIONS)
    register_obs_tools(server)
    register_k8s_tools(server)
    register_pricing_tools(server)
    register_mrs_tools(server)
    register_profile_tools(server)
    register_compute_tools(server)
    register_api_tools(server)
    register_serverless_tools(server)
    register_database_tools(server)
    register_sfs_tools(server)
    register_observability_tools(server)
    register_containers_tools(server)
    register_ssh_tools(server)
    return server


mcp = create_server()


def generate_config() -> None:
    python_path = sys.executable
    config = {"mcpServers": {"huawei-cloud": {"command": python_path, "args": ["-m", "mcp_hwc"]}}}
    print(json.dumps(config, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Huawei Cloud MCP Server")
    parser.add_argument(
        "--generate-config", action="store_true", help="Generate MCP client configuration"
    )
    args, _unknown = parser.parse_known_args()

    if args.generate_config:
        generate_config()
        return

    mcp.run(transport="stdio")
