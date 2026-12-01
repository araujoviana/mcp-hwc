from __future__ import annotations

from typing import TYPE_CHECKING

from mcp_hwc.core import service_factory

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP


def ssh_execute(
    host: str,
    username: str,
    command: str,
    port: int = 22,
    password: str | None = None,
    private_key_path: str | None = None,
    allow_unknown_host: bool = True,
    connect_timeout: int = 20,
    command_timeout: int = 300,
) -> dict[str, object]:
    """Run a shell command on an SSH-accessible host.

    First contact with a host trusts and pins its key in ~/.mcp-hwc/known_hosts (set
    MCP_HWC_KNOWN_HOSTS to relocate); a later key change is rejected. Pass
    allow_unknown_host=False to refuse hosts that are not already trusted.
    """
    return service_factory._run_tool_call(
        lambda: service_factory.get_ssh_service().execute(
            host=host,
            username=username,
            command=command,
            port=port,
            password=password,
            private_key_path=private_key_path,
            allow_unknown_host=allow_unknown_host,
            connect_timeout=connect_timeout,
            command_timeout=command_timeout,
        )
    )


def ssh_upload_file(
    host: str,
    username: str,
    local_path: str,
    remote_path: str,
    port: int = 22,
    password: str | None = None,
    private_key_path: str | None = None,
    allow_unknown_host: bool = True,
    connect_timeout: int = 20,
) -> dict[str, object]:
    """Upload a local file to an SSH-accessible host using SFTP.

    First contact with a host trusts and pins its key in ~/.mcp-hwc/known_hosts (set
    MCP_HWC_KNOWN_HOSTS to relocate); a later key change is rejected. Pass
    allow_unknown_host=False to refuse hosts that are not already trusted.
    """
    return service_factory._run_tool_call(
        lambda: service_factory.get_ssh_service().upload_file(
            host=host,
            username=username,
            local_path=local_path,
            remote_path=remote_path,
            port=port,
            password=password,
            private_key_path=private_key_path,
            allow_unknown_host=allow_unknown_host,
            connect_timeout=connect_timeout,
        )
    )


def ssh_download_file(
    host: str,
    username: str,
    remote_path: str,
    local_path: str,
    port: int = 22,
    password: str | None = None,
    private_key_path: str | None = None,
    allow_unknown_host: bool = True,
    connect_timeout: int = 20,
) -> dict[str, object]:
    """Download a remote file from an SSH-accessible host using SFTP.

    First contact with a host trusts and pins its key in ~/.mcp-hwc/known_hosts (set
    MCP_HWC_KNOWN_HOSTS to relocate); a later key change is rejected. Pass
    allow_unknown_host=False to refuse hosts that are not already trusted.
    """
    return service_factory._run_tool_call(
        lambda: service_factory.get_ssh_service().download_file(
            host=host,
            username=username,
            remote_path=remote_path,
            local_path=local_path,
            port=port,
            password=password,
            private_key_path=private_key_path,
            allow_unknown_host=allow_unknown_host,
            connect_timeout=connect_timeout,
        )
    )


def register_ssh_tools(mcp: FastMCP) -> None:
    mcp.tool()(ssh_execute)
    mcp.tool()(ssh_upload_file)
    mcp.tool()(ssh_download_file)
