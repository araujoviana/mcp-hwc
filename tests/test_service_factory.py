from __future__ import annotations

import decimal
from unittest.mock import MagicMock

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from mcp_hwc.core import service_factory


def test_resolve_sdk_region_precedence() -> None:
    assert service_factory.resolve_sdk_region("sa-brazil-1", {"region": "la-south-2"}, None) == "sa-brazil-1"
    assert service_factory.resolve_sdk_region(None, {"region_id": "la-south-2"}, None) == "la-south-2"
    assert service_factory.resolve_sdk_region(None, {"body": {"region": "ap-southeast-1"}}, None) == "ap-southeast-1"
    assert (
        service_factory.resolve_sdk_region(
            None,
            None,
            "https://ecs.la-north-2.myhuaweicloud.com",
        )
        == "la-north-2"
    )
    assert (
        service_factory.resolve_sdk_region(
            None,
            None,
            "https://iam.ap-southeast-3.myhuaweicloud.eu",
        )
        == "ap-southeast-3"
    )
    assert service_factory.resolve_sdk_region(None, None, None) is None


def test_get_resolved_sdk_service_resolves_alias(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}
    sentinel = object()

    def fake_get_sdk_service(
        service_name: str,
        api_version: str | None = None,
        region: str | None = None,
        project_id: str | None = None,
        domain_id: str | None = None,
        endpoint: str | None = None,
    ) -> object:
        captured.update(
            {
                "service_name": service_name,
                "api_version": api_version,
                "region": region,
                "project_id": project_id,
                "domain_id": domain_id,
                "endpoint": endpoint,
            }
        )
        return sentinel

    monkeypatch.setattr(service_factory, "get_sdk_service", fake_get_sdk_service)

    result = service_factory.get_resolved_sdk_service("TaurusDB", region="sa-brazil-1")

    assert result is sentinel
    assert captured["service_name"] == "taurusdb"
    assert captured["region"] == "sa-brazil-1"


def test_run_tool_call_wraps_decimal_invalid_operation() -> None:
    def bad_decimal() -> None:
        decimal.Decimal("not-a-number")

    with pytest.raises(ToolError):
        service_factory.run_tool_call(bad_decimal)


def test_clear_caches_closes_obs_service_when_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    service_factory.clear_caches()
    fake_obs = MagicMock()
    monkeypatch.setattr(service_factory.ObsConfig, "from_env", classmethod(lambda cls: object()))
    monkeypatch.setattr(service_factory.ObsService, "from_config", classmethod(lambda cls, cfg: fake_obs))

    obs = service_factory.get_obs_service()
    assert obs is fake_obs
    assert service_factory.get_obs_service.cache_info().currsize == 1

    service_factory.clear_caches()

    fake_obs.close.assert_called_once()
    assert service_factory.get_obs_service.cache_info().currsize == 0
