from __future__ import annotations

from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from mcp_hwc.core import service_factory
from mcp_hwc.core.output_limits import MaxOutputChars, truncate_text
from mcp_hwc.core.tool_registry import ToolRegistry
from mcp_hwc.schemas.outputs import SshExecOutput, SshTransferOutput

_DESTRUCTIVE_CLOUD = ToolAnnotations(
    readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=True
)
_DESTRUCTIVE_IDEMPOTENT_CLOUD = ToolAnnotations(
    readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=True
)


def ssh_exec_command(
    host: Annotated[str, Field(description="Target SSH hostname or IP.")],
    username: Annotated[str, Field(description="SSH login username.")],
    command: Annotated[str, Field(description="Shell command to execute remotely.")],
    port: Annotated[int, Field(description="SSH port.", ge=1, le=65535)] = 22,
    private_key_path: Annotated[
        str | None,
        Field(description="Local path to SSH private key."),
    ] = None,
    password: Annotated[
        str | None,
        Field(description="SSH password (prefer private_key_path)."),
    ] = None,
    allow_unknown_host: Annotated[
        bool,
        Field(description="Trust and pin unknown host key on first use (default false)."),
    ] = False,
    command_timeout: Annotated[int, Field(description="Execution timeout in seconds.", ge=1)] = 300,
    max_output_chars: MaxOutputChars = None,
) -> SshExecOutput:
    """Execute a shell command on a remote host over SSH (strict host-key check by default)."""
    result = service_factory._run_tool_call(
        lambda: service_factory.get_ssh_service().execute(
            host=host,
            username=username,
            command=command,
            port=port,
            password=password,
            private_key_path=private_key_path,
            allow_unknown_host=allow_unknown_host,
            command_timeout=command_timeout,
        )
    )
    result["stdout"] = truncate_text(result.get("stdout"), max_output_chars)
    result["stderr"] = truncate_text(result.get("stderr"), max_output_chars)
    return SshExecOutput.model_validate(result)


def ssh_upload_file(
    host: Annotated[str, Field(description="Target SSH hostname or IP.")],
    username: Annotated[str, Field(description="SSH login username.")],
    local_path: Annotated[str, Field(description="Local source file path.")],
    remote_path: Annotated[str, Field(description="Remote destination file path.")],
    port: Annotated[int, Field(description="SSH port.", ge=1, le=65535)] = 22,
    private_key_path: Annotated[
        str | None,
        Field(description="Local path to SSH private key."),
    ] = None,
    password: Annotated[
        str | None,
        Field(description="SSH password (prefer private_key_path)."),
    ] = None,
    allow_unknown_host: Annotated[
        bool,
        Field(description="Trust and pin unknown host key on first use (default false)."),
    ] = False,
) -> SshTransferOutput:
    """Upload a local file to a remote host over SFTP (strict host-key check by default)."""
    result = service_factory._run_tool_call(
        lambda: service_factory.get_ssh_service().upload_file(
            host=host,
            username=username,
            local_path=local_path,
            remote_path=remote_path,
            port=port,
            password=password,
            private_key_path=private_key_path,
            allow_unknown_host=allow_unknown_host,
        )
    )
    return SshTransferOutput.model_validate(result)


def ssh_download_file(
    host: Annotated[str, Field(description="Source SSH hostname or IP.")],
    username: Annotated[str, Field(description="SSH login username.")],
    remote_path: Annotated[str, Field(description="Remote source file path.")],
    local_path: Annotated[str, Field(description="Local destination file path.")],
    port: Annotated[int, Field(description="SSH port.", ge=1, le=65535)] = 22,
    private_key_path: Annotated[
        str | None,
        Field(description="Local path to SSH private key."),
    ] = None,
    password: Annotated[
        str | None,
        Field(description="SSH password (prefer private_key_path)."),
    ] = None,
    allow_unknown_host: Annotated[
        bool,
        Field(description="Trust and pin unknown host key on first use (default false)."),
    ] = False,
) -> SshTransferOutput:
    """Download a remote file to local disk over SFTP (strict host-key check by default)."""
    result = service_factory._run_tool_call(
        lambda: service_factory.get_ssh_service().download_file(
            host=host,
            username=username,
            remote_path=remote_path,
            local_path=local_path,
            port=port,
            password=password,
            private_key_path=private_key_path,
            allow_unknown_host=allow_unknown_host,
        )
    )
    return SshTransferOutput.model_validate(result)


def register_ssh_tools(registry: ToolRegistry) -> None:
    registry.tool(
        "ssh",
        name="ssh_exec_command",
        title="Execute SSH Command",
        annotations=_DESTRUCTIVE_CLOUD,
    )(ssh_exec_command)
    registry.tool(
        "ssh",
        name="ssh_upload_file",
        title="Upload File via SFTP",
        annotations=_DESTRUCTIVE_IDEMPOTENT_CLOUD,
    )(ssh_upload_file)
    registry.tool(
        "ssh",
        name="ssh_download_file",
        title="Download File via SFTP",
        annotations=_DESTRUCTIVE_IDEMPOTENT_CLOUD,
    )(ssh_download_file)
