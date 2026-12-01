import pytest
from mcp.server.mcpserver import MCPServer

from mcp_hwc.core.tool_registry import ToolRegistry
from mcp_hwc.routers.k8s import register_k8s_tools
from mcp_hwc.routers.obs import register_obs_tools
from mcp_hwc.routers.pricing import register_pricing_tools


@pytest.mark.anyio
async def test_obs_tools_registration():
    mcp = MCPServer("test")
    registry = ToolRegistry()
    register_obs_tools(registry)
    registry.apply_to(mcp, enabled_toolsets={"storage"})
    tools = await mcp.list_tools()
    tool_names = {t.name for t in tools}
    assert {
        "obs_list_buckets",
        "obs_create_bucket",
        "obs_list_objects",
        "obs_get_object",
        "obs_put_object",
        "obs_download_object",
        "obs_delete_resource",
    }.issubset(tool_names)


@pytest.mark.anyio
async def test_k8s_tools_registration():
    mcp = MCPServer("test")
    registry = ToolRegistry()
    register_k8s_tools(registry)
    registry.apply_to(mcp, enabled_toolsets={"kubernetes"})
    tools = await mcp.list_tools()
    tool_names = {t.name for t in tools}
    assert {
        "cce_create_kubeconfig",
        "cce_wait_resource",
        "k8s_get_resource",
        "k8s_apply_manifest",
        "k8s_get_logs",
        "k8s_exec_pod",
    }.issubset(tool_names)
    assert "helm_action" not in tool_names


@pytest.mark.anyio
async def test_pricing_tools_registration():
    mcp = MCPServer("test")
    registry = ToolRegistry()
    register_pricing_tools(registry)
    registry.apply_to(mcp, enabled_toolsets={"pricing"})
    tools = await mcp.list_tools()
    tool_names = {t.name for t in tools}
    assert {
        "pricing_discover_specs",
        "pricing_create_quote",
        "pricing_list_quotes",
        "pricing_get_quote",
    }.issubset(tool_names)
