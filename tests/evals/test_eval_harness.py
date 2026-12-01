from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Annotated

import pytest
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

import mcp_hwc.core.service_factory as service_factory
from tests.evals.eval_catalog import main, run_eval

_EXPECTED_METRIC_KEYS = {
    "tool_count",
    "resource_count",
    "total_chars",
    "est_tokens_div4",
    "params_total",
    "params_with_description",
    "tools_with_title",
    "tools_with_annotations",
    "tools_with_structured_output_schema",
    "tools_mixing_read_write",
}


@pytest.mark.anyio
async def test_run_eval_baseline_returns_metrics_and_14_scenarios() -> None:
    report = await run_eval()

    metrics = report["metrics"]
    assert set(metrics) == _EXPECTED_METRIC_KEYS
    assert metrics["tool_count"] >= 1
    assert metrics["total_chars"] > 0
    assert metrics["est_tokens_div4"] == round(metrics["total_chars"] / 4)
    assert metrics["params_total"] > 0

    scenarios = report["scenarios"]
    assert len(scenarios) == 14
    assert [s["id"] for s in scenarios] == [f"E{idx:02d}" for idx in range(1, 15)]
    for scenario in scenarios:
        assert isinstance(scenario["title"], str) and scenario["title"]
        assert isinstance(scenario["passed"], bool)
        assert isinstance(scenario["reason"], str) and scenario["reason"]
        assert isinstance(scenario["expected_tools"], list)
        assert isinstance(scenario["observed_tools"], list)

    summary = report["summary"]
    assert summary["scenarios_total"] == 14
    assert summary["scenarios_passed"] + summary["scenarios_failed"] == 14

    # Baseline 0.4.0 invariants (skip only if catalog has already migrated to 0.5.0)
    if metrics["tool_count"] == 34 and metrics["tools_with_annotations"] == 0:
        assert metrics["params_with_description"] == 0
        assert metrics["tools_with_title"] == 0
        assert metrics["tools_with_structured_output_schema"] == 0
        assert metrics["tools_mixing_read_write"] >= 12
        assert summary["scenarios_passed"] == 0


def test_eval_cli_writes_json_and_prints_summary(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    output_path = tmp_path / "baseline.json"
    exit_code = main(["--output", str(output_path)])

    assert exit_code == 0
    assert output_path.exists()

    parsed = json.loads(output_path.read_text(encoding="utf-8"))
    assert set(parsed["metrics"]) == _EXPECTED_METRIC_KEYS
    assert len(parsed["scenarios"]) == 14

    stdout = capsys.readouterr().out
    assert "Catalog Metrics:" in stdout
    assert "E01 [" in stdout
    assert "E14 [" in stdout


class _OkOutput(BaseModel):
    ok: bool = Field(description="Operation status.")


class _LtsOutput(BaseModel):
    matched_count: int = Field(description="Matched log rows.")
    logs: list[dict[str, object]] = Field(description="Log records.")


class _EcsOutput(BaseModel):
    selected: dict[str, object] = Field(description="Selected VM parameters.")


def _build_compliant_mock_server() -> MCPServer:
    """Offline mock server simulating the redesigned 0.5.0 catalog contracts."""
    read_only = os.environ.get("MCP_HWC_READ_ONLY") == "1"
    toolsets = set(
        (os.environ.get("MCP_HWC_TOOLSETS") or "default").replace(" ", "").split(",")
    )
    server = MCPServer("mock-hwc-v2")

    ro_ann = ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True
    )
    ro_local = ToolAnnotations(
        readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False
    )
    switch_ann = ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
    )
    write_destr = ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=True
    )
    write_create = ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True
    )

    @server.tool(title="List Account Profiles", annotations=ro_local)
    def account_list_profiles() -> _OkOutput:
        return _OkOutput(ok=True)

    @server.tool(title="List OBS Buckets", annotations=ro_ann)
    def obs_list_buckets(
        bucket_name: Annotated[str | None, Field(description="Optional bucket filter.")] = None,
    ) -> _OkOutput:
        return _OkOutput(ok=True)

    @server.tool(title="Get OBS Object", annotations=ro_ann)
    def obs_get_object(
        bucket_name: Annotated[str, Field(description="Bucket name.")],
        object_key: Annotated[str, Field(description="Object key.")],
    ) -> _OkOutput:
        return _OkOutput(ok=True)

    @server.tool(title="List ECS Flavors", annotations=ro_ann)
    def ecs_list_flavors(
        region: Annotated[str, Field(description="Huawei Cloud region.")],
        eni_required: Annotated[bool, Field(description="Filter ENI support.")] = False,
    ) -> _OkOutput:
        return _OkOutput(ok=True)

    @server.tool(title="Query LTS Logs", annotations=ro_ann)
    def lts_query_logs(
        log_group: Annotated[str, Field(description="LTS log group name or ID.")],
        region: Annotated[str | None, Field(description="Region code or alias.")] = None,
        contains_text: Annotated[str | None, Field(description="Substring filter.")] = None,
        limit: Annotated[int, Field(description="Max logs.")] = 100,
    ) -> _LtsOutput:
        svc = service_factory.get_resolved_sdk_service("lts", region=region)
        logs_resp = svc.call_operation("list_logs", {"log_group": log_group, "limit": limit})
        logs = logs_resp.get("response", {}).get("logs", [])
        return _LtsOutput(matched_count=len(logs), logs=logs)

    @server.tool(title="Call Read-Only API", annotations=ro_ann)
    def api_read(
        service: Annotated[str, Field(description="Service name.")],
        operation: Annotated[str, Field(description="Operation name.")],
        region: Annotated[str | None, Field(description="Optional region.")] = None,
        api_version: Annotated[str | None, Field(description="Optional API version.")] = None,
    ) -> _OkOutput:
        if (service, operation) in {
            ("workspace", "reset_random_password"),
            ("ecs", "delete_servers"),
        }:
            raise ToolError(f"Operation '{service}.{operation}' is not read-only; use api_write.")
        return _OkOutput(ok=True)

    if "kubernetes" in toolsets:

        @server.tool(title="Get Pod Logs", annotations=ro_ann)
        def k8s_get_logs(
            kubeconfig_path: Annotated[str, Field(description="Path to kubeconfig.")],
            pod: Annotated[str, Field(description="Pod name.")],
        ) -> _OkOutput:
            return _OkOutput(ok=True)

    if not read_only:

        @server.tool(title="Switch Account Profile", annotations=switch_ann)
        def account_switch_profile(
            name: Annotated[str, Field(description="Profile name.")],
        ) -> _OkOutput:
            return _OkOutput(ok=True)

        @server.tool(title="Call Mutating API", annotations=write_destr)
        def api_write(
            service: Annotated[str, Field(description="Service name.")],
            operation: Annotated[str, Field(description="Operation name.")],
        ) -> _OkOutput:
            return _OkOutput(ok=True)

        @server.tool(title="Create ECS VM", annotations=write_create)
        def ecs_create_vm(
            region: Annotated[str, Field(description="Huawei Cloud region.")],
            public_access: Annotated[bool, Field(description="Attach public EIP.")] = False,
            ssh_cidr: Annotated[str | None, Field(description="Allowed SSH CIDR.")] = None,
        ) -> _EcsOutput:
            return _EcsOutput(selected={"public_access": public_access, "ssh_cidr": ssh_cidr})

        @server.tool(title="Upload OBS Object", annotations=write_destr)
        def obs_put_object(
            bucket_name: Annotated[str, Field(description="Bucket name.")],
            object_key: Annotated[str | None, Field(description="Object key.")] = None,
            content: Annotated[str | None, Field(description="Inline text content.")] = None,
            source_path: Annotated[str | None, Field(description="Local file path.")] = None,
        ) -> _OkOutput:
            return _OkOutput(ok=True)

        @server.tool(title="Delete OBS Resource", annotations=write_destr)
        def obs_delete_resource(
            bucket_name: Annotated[str, Field(description="Bucket name.")],
            object_key: Annotated[str | None, Field(description="Optional object key.")] = None,
        ) -> _OkOutput:
            return _OkOutput(ok=True)

    return server


@pytest.mark.anyio
async def test_run_eval_passes_on_compliant_mock_server() -> None:
    report = await run_eval(server_factory=_build_compliant_mock_server)
    metrics = report["metrics"]

    assert metrics["tools_with_title"] == metrics["tool_count"]
    assert metrics["tools_with_annotations"] == metrics["tool_count"]
    assert metrics["tools_with_structured_output_schema"] == metrics["tool_count"]
    assert metrics["params_with_description"] == metrics["params_total"]
    assert metrics["tools_mixing_read_write"] == 0

    failed = [s for s in report["scenarios"] if not s["passed"]]
    assert failed == []
    assert report["summary"]["scenarios_passed"] == 14
