"""Tests for output budgets, field projection and the compact service listing."""

from __future__ import annotations

import json

import pytest

from mcp_hwc.core import service_factory
from mcp_hwc.core.output_limits import (
    DEFAULT_MAX_OUTPUT_CHARS,
    MAX_OUTPUT_CHARS_CEILING,
    MAX_OUTPUT_CHARS_ENV,
    resolve_max_output_chars,
    truncate_text,
)
from mcp_hwc.core.response_compaction import compact_to_budget, slim_call_result
from mcp_hwc.core.sdk_service import list_supported_services, project_response_fields
from mcp_hwc.routers import api as api_router
from mcp_hwc.routers import compute as compute_router
from mcp_hwc.routers import obs as obs_router
from mcp_hwc.routers import ssh as ssh_router
from mcp_hwc.utils import polling as polling_utils

# --- output_limits ---


def test_resolve_max_output_chars_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(MAX_OUTPUT_CHARS_ENV, raising=False)
    assert resolve_max_output_chars() == DEFAULT_MAX_OUTPUT_CHARS

    monkeypatch.setenv(MAX_OUTPUT_CHARS_ENV, "5000")
    assert resolve_max_output_chars() == 5000
    assert resolve_max_output_chars(123) == 123


def test_resolve_max_output_chars_clamps_and_validates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(MAX_OUTPUT_CHARS_ENV, raising=False)
    assert resolve_max_output_chars(10**9) == MAX_OUTPUT_CHARS_CEILING
    with pytest.raises(ValueError):
        resolve_max_output_chars(0)

    monkeypatch.setenv(MAX_OUTPUT_CHARS_ENV, "lots")
    with pytest.raises(ValueError, match=MAX_OUTPUT_CHARS_ENV):
        resolve_max_output_chars()


def test_truncate_text_keeps_short_text_and_none() -> None:
    assert truncate_text("short", 100) == "short"
    assert truncate_text(None, 100) is None


def test_truncate_text_cuts_middle_and_keeps_tail_longer_than_head() -> None:
    text = "H" * 500 + "M" * 5000 + "T" * 500
    out = truncate_text(text, 1000)

    assert out is not None
    assert out.startswith("H" * 250)
    assert out.endswith("T" * 500)
    assert "chars omitted" in out
    assert "max_output_chars" in out
    assert len(out) < 1300


# --- compaction budget ---


def test_compact_to_budget_halves_list_until_it_fits() -> None:
    value = {"items": [{"id": str(i), "pad": "x" * 100} for i in range(100)]}

    shown, truncations = compact_to_budget(value, max_items=0, max_chars=2000)

    assert len(json.dumps(shown, separators=(",", ":"))) <= 2000
    assert truncations[0]["total"] == 100
    # The largest cap that fits is chosen, not just the first power of two below it.
    one_more, _ = compact_to_budget(value, max_items=len(shown["items"]) + 1, max_chars=10**6)
    assert len(json.dumps(one_more, separators=(",", ":"))) > 2000


def test_compact_to_budget_leaves_small_values_alone() -> None:
    shown, truncations = compact_to_budget({"items": [1, 2, 3]}, max_chars=2000)
    assert shown == {"items": [1, 2, 3]}
    assert truncations == []


def test_compact_to_budget_can_keep_empty_values() -> None:
    manifest = {"volumes": [{"name": "tmp", "emptyDir": {}}]}

    kept, _ = compact_to_budget(manifest, strip_empty=False)
    stripped, _ = compact_to_budget(manifest)

    assert kept == manifest
    assert stripped == {"volumes": [{"name": "tmp"}]}


def test_slim_call_result_reports_truncation_under_truncated_key() -> None:
    result = {
        "service": "ims",
        "response": {"images": [{"id": str(i), "pad": "x" * 200} for i in range(500)]},
    }

    slim = slim_call_result(result, max_items=0, max_chars=3000)

    assert "_truncated" not in slim
    assert slim["truncated"]["lists"][0]["total"] == 500
    assert "fields" in slim["truncated"]["hint"]


# --- field projection ---

_SGS = {
    "security_groups": [
        {"id": "1", "name": "a", "rules": [{"id": "r1", "port": 22}]},
        {"id": "2", "name": "b", "rules": []},
    ],
    "count": 2,
}


def test_projection_plain_names_keep_working() -> None:
    assert project_response_fields(_SGS, ["id", "name"]) == {
        "security_groups": [{"id": "1", "name": "a"}, {"id": "2", "name": "b"}]
    }


def test_projection_accepts_dotted_paths_through_lists() -> None:
    assert project_response_fields(_SGS, ["security_groups.name"]) == {
        "security_groups": [{"name": "a"}, {"name": "b"}]
    }
    assert project_response_fields(_SGS, ["security_groups[].rules.port"]) == {
        "security_groups": [{"rules": [{"port": 22}]}, {"rules": []}]
    }


def test_projection_merges_several_paths() -> None:
    assert project_response_fields(_SGS, ["security_groups.id", "security_groups.name", "count"]) == {
        "security_groups": [{"id": "1", "name": "a"}, {"id": "2", "name": "b"}],
        "count": 2,
    }


def test_projection_without_any_match_raises_with_available_keys() -> None:
    with pytest.raises(ValueError) as exc_info:
        project_response_fields(_SGS, ["nope.at.all"])

    message = str(exc_info.value)
    assert "nope.at.all" in message
    assert "security_groups" in message
    assert "id, name, rules" in message


def test_projection_on_empty_list_is_not_an_error() -> None:
    assert project_response_fields({"vpcs": []}, ["id"]) == {}


# --- api_list_services ---


def test_list_services_without_query_is_compact() -> None:
    result = list_supported_services()

    assert result["returned_count"] == result["total_count"]
    assert len(json.dumps(result)) < 25_000
    for entry in result["services"]:
        assert set(entry) <= {"service", "display_name", "aliases"}


def test_list_services_query_matches_names_only_not_prerequisites() -> None:
    names = {entry["service"] for entry in list_supported_services("ecs")["services"]}

    assert "ecs" in names
    assert "cbh" not in names  # only mentions ecs as a prerequisite
    assert "codearts_deploy" not in names


def test_list_services_query_adds_details_without_dead_fields() -> None:
    entry = next(e for e in list_supported_services("ecs")["services"] if e["service"] == "ecs")

    assert entry["default_api_version"] == "v2"
    assert entry["provisioning_prerequisites"] == ["vpc", "ims"]
    for dead in ("service_tools", "tool_prefix", "implementation", "sdk_package_root"):
        assert dead not in entry


# --- router behaviour ---


def test_wait_condition_returns_slim_value_and_no_last_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    big = [{"id": str(i), "pad": "x" * 300} for i in range(200)]

    class FakeService:
        def call_operation(self, operation: str, parameters=None) -> dict[str, object]:
            return {"service": "vpc", "region": "r1", "response": {"items": big}}

    monkeypatch.setattr(
        service_factory, "get_resolved_sdk_service", lambda *a, **k: FakeService()
    )
    monkeypatch.setattr(polling_utils.time, "sleep", lambda _: None)

    result = api_router.api_wait_condition(
        service="vpc",
        operation="list_vpcs",
        response_path="response.items",
        region="r1",
    )

    dumped = result.model_dump(exclude_none=True)
    assert "last_result" not in dumped
    assert len(json.dumps(dumped)) < DEFAULT_MAX_OUTPUT_CHARS + 2000
    assert len(result.value) < 200
    assert result.truncated is not None


def test_obs_list_objects_drops_owner_and_null_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeObs:
        def list_objects(self, **kwargs):
            return {
                "bucket": "b",
                "region": "r1",
                "objects": [
                    {
                        "key": "a.txt",
                        "size": 1,
                        "etag": "e",
                        "storage_class": "STANDARD",
                        "owner_id": "o",
                        "owner_name": None,
                    }
                ],
            }

    monkeypatch.setattr(service_factory, "get_obs_service", lambda: FakeObs())

    result = obs_router.obs_list_objects("b")

    assert result.objects == [{"key": "a.txt", "size": 1, "etag": "e", "storage_class": "STANDARD"}]


def test_ecs_list_flavors_drops_id_when_equal_to_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_factory, "get_sdk_service", lambda *a, **k: object())
    monkeypatch.setattr(
        compute_router,
        "list_compatible_ecs_flavors",
        lambda *a, **k: [
            {"id": "c6.large.2", "name": "c6.large.2", "vcpus": 2},
            {"id": "internal-1", "name": "c6.xlarge.2", "vcpus": 4},
        ],
    )

    result = compute_router.ecs_list_flavors(region="sa-brazil-1")

    assert result.flavors[0] == {"name": "c6.large.2", "vcpus": 2}
    assert result.flavors[1]["id"] == "internal-1"


def test_ssh_exec_command_truncates_long_output(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeSsh:
        def execute(self, **kwargs):
            return {
                "host": "h",
                "port": 22,
                "username": "u",
                "command": "cat big",
                "exit_status": 0,
                "stdout": "A" * 50_000,
                "stderr": "",
            }

    monkeypatch.setattr(service_factory, "get_ssh_service", lambda: FakeSsh())

    default = ssh_router.ssh_exec_command("h", "u", "cat big")
    assert len(default.stdout) < DEFAULT_MAX_OUTPUT_CHARS + 300
    assert "chars omitted" in default.stdout

    raised = ssh_router.ssh_exec_command("h", "u", "cat big", max_output_chars=100_000)
    assert len(raised.stdout) == 50_000


def test_api_read_with_fields_lifts_the_default_item_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [{"id": str(i), "name": f"n{i}", "pad": "x" * 50} for i in range(60)]

    class FakeService:
        _spec = None

        def call_operation(self, operation: str, parameters=None, fields=None):
            data = project_response_fields({"items": rows}, fields)
            return {"service": "vpc", "operation": operation, "region": "r1", "response": data}

    monkeypatch.setattr(
        service_factory, "get_resolved_sdk_service", lambda *a, **k: FakeService()
    )

    without = api_router.api_read("vpc", "list_vpcs", region="r1")
    with_fields = api_router.api_read("vpc", "list_vpcs", region="r1", fields=["id", "name"])
    explicit = api_router.api_read(
        "vpc", "list_vpcs", region="r1", fields=["id", "name"], max_items=5
    )

    assert len(without.response["items"]) == 20
    assert len(with_fields.response["items"]) == 60
    assert with_fields.truncated is None
    assert len(explicit.response["items"]) == 5
