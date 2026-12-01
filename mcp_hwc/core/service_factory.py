from __future__ import annotations

import decimal
import os
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar
from urllib.parse import urlparse

from pydantic import ValidationError

from mcp_hwc.cloud_services.cli_service import (
    DEFAULT_TOOL_IMAGES,
    CliService,
    ContainerMount,
)
from mcp_hwc.cloud_services.obs_service import ObsService
from mcp_hwc.cloud_services.ssh_service import SshService
from mcp_hwc.core.config import CloudApiConfig, ObsConfig
from mcp_hwc.core.sdk_service import HuaweiCloudSdkService, resolve_service_spec
from mcp_hwc.pricing.bss_pricing import BssPricingBackend
from mcp_hwc.pricing.persistence import QuoteStore

if TYPE_CHECKING:
    pass

T = TypeVar("T")


@lru_cache(maxsize=1)
def get_obs_service() -> ObsService:
    return ObsService.from_config(ObsConfig.from_env())


@lru_cache(maxsize=1)
def get_ssh_service() -> SshService:
    return SshService()


@lru_cache(maxsize=1)
def get_cli_service() -> CliService:
    return CliService()


@lru_cache(maxsize=1)
def get_bss_pricing_backend() -> BssPricingBackend:
    return BssPricingBackend(CloudApiConfig.from_env("BSS"))


@lru_cache(maxsize=1)
def get_quote_store() -> QuoteStore:
    return QuoteStore()


@lru_cache(maxsize=128)
def get_sdk_service(
    service_name: str,
    api_version: str | None = None,
    region: str | None = None,
    project_id: str | None = None,
    domain_id: str | None = None,
    endpoint: str | None = None,
) -> HuaweiCloudSdkService:
    resolved_spec = resolve_service_spec(service_name, api_version)
    return HuaweiCloudSdkService(
        CloudApiConfig.from_env(
            resolved_spec.env_key,
            region=region,
            project_id=project_id,
            domain_id=domain_id,
            endpoint=endpoint,
        ),
        resolved_spec.name,
        api_version=resolved_spec.api_version,
    )


def resolve_sdk_region(
    region: str | None,
    parameters: dict[str, object] | None,
    endpoint: str | None,
) -> str | None:
    if region:
        return region

    if parameters:
        direct_region = parameters.get("region") or parameters.get("region_id")
        if isinstance(direct_region, str) and direct_region.strip():
            return direct_region

        body = parameters.get("body")
        if isinstance(body, dict):
            nested_region = body.get("region") or body.get("region_id")
            if isinstance(nested_region, str) and nested_region.strip():
                return nested_region

    if endpoint:
        host = urlparse(endpoint).netloc.lower()
        parts = host.split(".")
        if len(parts) >= 4 and parts[-2:] in (["myhuaweicloud", "com"], ["myhuaweicloud", "eu"]):
            return parts[-3]

    return None


def get_resolved_sdk_service(
    service_name: str,
    api_version: str | None = None,
    region: str | None = None,
    project_id: str | None = None,
    domain_id: str | None = None,
    endpoint: str | None = None,
) -> HuaweiCloudSdkService:
    resolved_spec = resolve_service_spec(service_name, api_version)
    return get_sdk_service(
        resolved_spec.name,
        api_version=resolved_spec.api_version,
        region=region,
        project_id=project_id,
        domain_id=domain_id,
        endpoint=endpoint,
    )


def get_cli_backend_from_env() -> str:
    return os.getenv("MCP_HWC_CLI_BACKEND", "").strip() or "auto"


def get_cli_image_from_env(tool_name: str) -> str | None:
    env_var = f"MCP_HWC_{tool_name.upper()}_IMAGE"
    return os.getenv(env_var, "").strip() or DEFAULT_TOOL_IMAGES.get(tool_name)


def execute_cli_tool(
    tool_name: str,
    args: list[str],
    *,
    execution_backend: str = "auto",
    container_image: str | None = None,
    env: dict[str, str] | None = None,
    input_text: str | None = None,
    working_directory: str | Path | None = None,
    mounts: list[ContainerMount] | None = None,
    network: str | None = None,
) -> dict[str, object]:
    cli_service = get_cli_service()
    resolved_image = container_image or DEFAULT_TOOL_IMAGES.get(tool_name)
    backend = cli_service.resolve_backend(
        tool_name,
        backend=execution_backend,
        container_image=resolved_image,
    )
    if backend == "local":
        return cli_service.execute_local(
            tool_name,
            args,
            env=env,
            input_text=input_text,
            working_directory=working_directory,
        )

    if resolved_image is None:
        raise ValueError(f"No default container image is configured for {tool_name}")

    return cli_service.execute_container(
        image=resolved_image,
        entrypoint=tool_name,
        args=args,
        env=env,
        input_text=input_text,
        working_directory=working_directory,
        mounts=mounts,
        network=network,
    )


def _run_tool_call(call: Callable[[], T]) -> T:
    from mcp.server.mcpserver.exceptions import ToolError

    from mcp_hwc.cloud_services.cli_service import CliServiceError
    from mcp_hwc.cloud_services.obs_service import ObsServiceError
    from mcp_hwc.cloud_services.ssh_service import SshServiceError
    from mcp_hwc.core.config import ConfigError
    from mcp_hwc.core.errors import HelperToolError
    from mcp_hwc.core.sdk_service import HuaweiCloudSdkError
    from mcp_hwc.pricing.bss_pricing import PricingNotAvailable

    try:
        return call()
    except ValidationError as exc:
        # Self-correcting error for LLM: provide explicit instructions on schema failure
        errors = []
        for error in exc.errors():
            loc = ".".join(str(i) for i in error["loc"])
            msg = error["msg"]
            errors.append(f"- {loc}: {msg}")

        error_details = "\n".join(errors)
        raise ToolError(
            "Invalid tool parameters provided. "
            f"Please correct the following and try again:\n{error_details}"
        ) from exc
    except (
        ConfigError,
        CliServiceError,
        HelperToolError,
        ObsServiceError,
        HuaweiCloudSdkError,
        PricingNotAvailable,
        SshServiceError,
        ValueError,
        decimal.InvalidOperation,
    ) as exc:
        msg = str(exc)
        # Enhance common flavor compatibility errors
        if "subeni quota is 0" in msg or "Eni network is not supported" in msg:
            msg += (
                ". Try using a different flavor that supports ENI. "
                "You can use `ecs_list_flavors` with `eni_required=True` to find one."
            )
        raise ToolError(msg) from exc


run_tool_call = _run_tool_call


def clear_caches() -> None:
    """Drop cached service clients so a credential/profile switch takes effect."""
    if get_obs_service.cache_info().currsize:
        try:
            get_obs_service().close()
        except Exception:  # noqa: BLE001 - best-effort cleanup, never block a switch
            pass
    get_obs_service.cache_clear()
    get_ssh_service.cache_clear()
    get_cli_service.cache_clear()
    get_sdk_service.cache_clear()
    get_bss_pricing_backend.cache_clear()
    get_quote_store.cache_clear()
