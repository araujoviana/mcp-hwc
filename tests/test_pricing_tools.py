from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest

from mcp_hwc.pricing.models import QuoteItem, QuoteResult, ResourceDescriptor
from mcp_hwc.pricing.persistence import QuoteStore


def test_resource_descriptor_from_tool_args() -> None:
    desc = ResourceDescriptor(
        service="ecs",
        spec="c6.large.2",
        region="sa-brazil-1",
        period_type="month",
        period_num=1,
        quantity=2,
    )
    assert desc.service == "ecs"
    assert desc.quantity == 2


def test_quote_export_csv() -> None:
    from mcp_hwc.pricing.tools import export_csv

    result = QuoteResult(
        quote_id=uuid.uuid4(),
        items=(
            QuoteItem(
                service="ecs",
                spec="c6.large.2",
                region="sa-brazil-1",
                period_type="month",
                period_num=1,
                quantity=1,
                unit_price=100.0,
                currency="USD",
            ),
            QuoteItem(
                service="rds",
                spec="mysql.ha.xlarge.4",
                region="sa-brazil-1",
                period_type="year",
                period_num=1,
                quantity=1,
                unit_price=5000.0,
                currency="USD",
            ),
        ),
        currency="USD",
        created_at=datetime.now(timezone.utc),
    )
    csv_text = export_csv(result)
    lines = csv_text.strip().split("\n")
    assert len(lines) == 3
    assert "ecs" in lines[1]
    assert "rds" in lines[2]


def test_quote_export_terraform() -> None:
    from mcp_hwc.pricing.tools import export_terraform

    result = QuoteResult(
        quote_id=uuid.uuid4(),
        items=(
            QuoteItem(
                service="ecs",
                spec="c6.large.2",
                region="sa-brazil-1",
                period_type="month",
                period_num=1,
                quantity=1,
                unit_price=100.0,
                currency="USD",
            ),
        ),
        currency="USD",
        created_at=datetime.now(timezone.utc),
    )
    tf_text = export_terraform(result)
    assert "huaweicloud_compute_instance" in tf_text
    assert "100.0" in tf_text


@pytest.mark.anyio
async def test_pricing_tools_registered_in_mcp() -> None:
    from mcp_hwc.server import create_server

    pricing_mcp = create_server(toolsets="pricing")
    tool_names = {t.name for t in await pricing_mcp.list_tools()}
    expected = {
        "pricing_discover_specs",
        "pricing_create_quote",
        "pricing_list_quotes",
        "pricing_get_quote",
    }
    assert expected.issubset(tool_names), f"Missing tools: {expected - tool_names}"


def test_catalog_fallback_specs_returns_known_service() -> None:
    from mcp_hwc.routers.pricing import _catalog_fallback_specs

    specs = _catalog_fallback_specs("ecs")
    assert len(specs) == 1
    assert specs[0]["resource_type"] == "hws.resource.type.ec2"


def test_catalog_fallback_specs_returns_empty_for_unknown() -> None:
    from mcp_hwc.routers.pricing import _catalog_fallback_specs

    specs = _catalog_fallback_specs("nonexistent")
    assert specs == []


def test_catalog_fallback_specs_filters_by_keyword() -> None:
    from mcp_hwc.routers.pricing import _catalog_fallback_specs

    specs = _catalog_fallback_specs("ecs", keyword="xyznope")
    assert specs == []


@pytest.mark.anyio
async def test_price_share_uses_service_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    from mcp_hwc.routers.pricing import pricing_get_quote

    store = QuoteStore()
    result = QuoteResult(
        quote_id=uuid.uuid4(),
        items=(
            QuoteItem(
                service="ecs",
                spec="c6.large.2",
                region="sa-brazil-1",
                period_type="month",
                period_num=1,
                quantity=1,
                unit_price=100.0,
                currency="USD",
            ),
        ),
        currency="USD",
        created_at=datetime.now(timezone.utc),
    )
    store.save(result)

    monkeypatch.setattr(
        "mcp_hwc.core.service_factory.get_quote_store",
        lambda: store,
    )

    output = pricing_get_quote(quote_id=str(result.quote_id), format="share_url")
    assert output.share_url is not None
    assert "calculator.html" in output.share_url
    assert "/ecs" in output.share_url
    assert output.method == "calculator_service_page"
