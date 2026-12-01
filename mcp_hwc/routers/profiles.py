from __future__ import annotations

from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from mcp_hwc.core import profiles as profiles_core
from mcp_hwc.core import service_factory
from mcp_hwc.core.tool_registry import ToolRegistry
from mcp_hwc.schemas.outputs import ProfileListOutput, ProfileSwitchOutput

_RO_LOCAL = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)
_WRITE_IDEMPOTENT_LOCAL = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
)


def account_list_profiles() -> ProfileListOutput:
    """List configured credential profiles (.env*) and which profile is active."""
    result = service_factory._run_tool_call(profiles_core.list_profiles)
    return ProfileListOutput.model_validate(result)


def account_switch_profile(
    name: Annotated[
        str,
        Field(description="Profile name (e.g. default, work)."),
    ],
) -> ProfileSwitchOutput:
    """Switch active Huawei Cloud credential profile and reset cached service clients."""

    def switch() -> dict[str, object]:
        result = profiles_core.switch_profile(name)
        service_factory.clear_caches()
        return result

    return ProfileSwitchOutput.model_validate(service_factory._run_tool_call(switch))


def register_profile_tools(registry: ToolRegistry) -> None:
    registry.tool(
        "account",
        name="account_list_profiles",
        title="List Account Profiles",
        annotations=_RO_LOCAL,
    )(account_list_profiles)
    registry.tool(
        "account",
        name="account_switch_profile",
        title="Switch Account Profile",
        annotations=_WRITE_IDEMPOTENT_LOCAL,
    )(account_switch_profile)
