from __future__ import annotations

import asyncio
import uuid
from typing import Annotated, Literal

from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from mcp_hwc.core import service_factory
from mcp_hwc.core.tool_registry import ToolRegistry
from mcp_hwc.pricing.bss_pricing import BssAccessDenied, PricingNotAvailable
from mcp_hwc.pricing.catalog import CLOUD_SERVICE_TYPES, RESOURCE_TYPES
from mcp_hwc.pricing.models import ResourceDescriptor
from mcp_hwc.pricing.tools import export_csv, export_json, export_terraform, format_text
from mcp_hwc.schemas.outputs import (
    PricingQuoteDetailOutput,
    PricingQuoteListOutput,
    PricingQuoteOutput,
    PricingSpecsOutput,
)

_RO_CLOUD = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True
)
_RO_LOCAL = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
)
_WRITE_CLOUD = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True
)


def _catalog_fallback_specs(
    service: str,
    keyword: str | None = None,
) -> list[dict[str, str]]:
    key = service.strip().lower()
    if key not in CLOUD_SERVICE_TYPES:
        return []
    entry = {
        "resource_type": RESOURCE_TYPES.get(key, ""),
        "resource_spec": "",
        "resource_spec_desc": f"Service '{service}' is known but spec discovery requires BSS API access.",
    }
    if keyword and keyword.lower() not in entry["resource_spec_desc"].lower():
        return []
    return [entry]


async def pricing_discover_specs(
    service: Annotated[str, Field(description="Service code (e.g. ecs, rds, evs).")],
    region: Annotated[str | None, Field(description="Optional region code or alias.")] = None,
    keyword: Annotated[str | None, Field(description="Optional keyword filter.")] = None,
) -> PricingSpecsOutput:
    """Discover billable resource types and specs for a Huawei Cloud service."""
    backend = service_factory.get_bss_pricing_backend()
    try:
        specs = await asyncio.to_thread(
            backend.discover_specs, service, region=region, keyword=keyword
        )
    except BssAccessDenied:
        specs = _catalog_fallback_specs(service, keyword=keyword)
        if not specs:
            raise ToolError(
                f"BSS API access denied (CBC.0156). Cannot discover specs for '{service}'. "
                f"Known services: {', '.join(sorted(CLOUD_SERVICE_TYPES.keys()))}"
            )
        return PricingSpecsOutput(
            service=service,
            region=region,
            specs=specs,
            count=len(specs),
            source="catalog_fallback",
        )
    except PricingNotAvailable:
        raise ToolError(
            f"Pricing not available for '{service}'. "
            f"Known services: {', '.join(sorted(CLOUD_SERVICE_TYPES.keys()))}"
        )
    except ValueError as exc:
        raise ToolError(str(exc)) from exc

    return PricingSpecsOutput(
        service=service,
        region=region,
        specs=specs,
        count=len(specs),
    )


async def pricing_create_quote(
    resources: Annotated[
        list[dict[str, object]],
        Field(description="Resources to price (each with service, spec, period_type, optional region/quantity/size)."),
    ],
    region: Annotated[
        str | None,
        Field(description="Default region code or alias for items omitting region."),
    ] = None,
) -> PricingQuoteOutput:
    """Calculate and save a Huawei Cloud pricing quote via BSS API."""
    if not resources:
        raise ToolError("resources cannot be empty")

    descs: list[ResourceDescriptor] = []
    for item in resources:
        r_region = str(item.get("region", "") or region or "")
        if not r_region:
            raise ToolError("region is required (per-resource or top-level)")
        size = item.get("size")
        if size is not None:
            size = float(size)
        descs.append(
            ResourceDescriptor(
                service=str(item["service"]),
                spec=str(item["spec"]),
                region=r_region,
                period_type=str(item["period_type"]),
                period_num=int(item.get("period_num", 1)),
                quantity=int(item.get("quantity", 1)),
                size=size,
            )
        )

    backend = service_factory.get_bss_pricing_backend()
    try:
        result = await asyncio.to_thread(backend.quote, descs)
    except BssAccessDenied as exc:
        raise ToolError(f"BSS pricing API access denied (CBC.0156): {exc}") from exc
    except PricingNotAvailable as exc:
        raise ToolError(f"BSS pricing API unavailable: {exc}") from exc
    except ValueError as exc:
        raise ToolError(str(exc)) from exc

    service_factory.get_quote_store().save(result)
    return PricingQuoteOutput.model_validate(
        {
            "text": format_text(result),
            **result.to_dict(),
        }
    )


def pricing_list_quotes(
    limit: Annotated[int, Field(description="Max quotes to list (1-200).", ge=1, le=200)] = 20,
    service: Annotated[str | None, Field(description="Optional service name filter.")] = None,
) -> PricingQuoteListOutput:
    """List locally saved pricing quotes."""
    result = service_factory._run_tool_call(
        lambda: {"quotes": service_factory.get_quote_store().list_quotes(limit=limit, service=service)}
    )
    return PricingQuoteListOutput.model_validate(result)


def pricing_get_quote(
    quote_id: Annotated[str, Field(description="Saved quote UUID.")],
    format: Annotated[
        Literal["summary", "json", "csv", "terraform", "share_url"],
        Field(description="Output format for the saved quote."),
    ] = "summary",
) -> PricingQuoteDetailOutput:
    """Retrieve, export, or get a calculator URL for a saved pricing quote."""

    def run() -> dict[str, object]:
        result = service_factory.get_quote_store().get(uuid.UUID(quote_id))
        if format == "summary":
            return {
                **result.to_dict(),
                "format": "summary",
                "text": format_text(result),
            }
        if format == "csv":
            return {"quote_id": quote_id, "format": "csv", "content": export_csv(result)}
        if format == "terraform":
            return {
                "quote_id": quote_id,
                "format": "terraform",
                "content": export_terraform(result),
            }
        if format == "json":
            return {"quote_id": quote_id, "format": "json", "content": export_json(result)}

        services = [item.service for item in result.items]
        primary_service = services[0] if services else None
        if primary_service and primary_service in CLOUD_SERVICE_TYPES:
            calculator_url = (
                f"https://www.huaweicloud.com/intl/en-us/pricing/calculator.html#/{primary_service}"
            )
            method = "calculator_service_page"
        else:
            calculator_url = "https://www.huaweicloud.com/intl/en-us/pricing.html"
            method = "calculator_landing_page"
        return {
            "quote_id": quote_id,
            "format": "share_url",
            "share_url": calculator_url,
            "method": method,
            "services": services,
            "note": (
                "The URL navigates to the calculator section for the primary service. "
                "Quote parameters must be re-entered in the calculator."
            ),
        }

    return PricingQuoteDetailOutput.model_validate(service_factory._run_tool_call(run))


def register_pricing_tools(registry: ToolRegistry) -> None:
    registry.tool(
        "pricing",
        name="pricing_discover_specs",
        title="Discover Pricing Specs",
        annotations=_RO_CLOUD,
    )(pricing_discover_specs)
    registry.tool(
        "pricing",
        name="pricing_create_quote",
        title="Create Pricing Quote",
        annotations=_WRITE_CLOUD,
    )(pricing_create_quote)
    registry.tool(
        "pricing",
        name="pricing_list_quotes",
        title="List Saved Quotes",
        annotations=_RO_LOCAL,
    )(pricing_list_quotes)
    registry.tool(
        "pricing",
        name="pricing_get_quote",
        title="Get or Export Quote",
        annotations=_RO_LOCAL,
    )(pricing_get_quote)
