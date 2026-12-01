from __future__ import annotations

import os
from typing import TYPE_CHECKING

from mcp_hwc.core import service_factory
from mcp_hwc.core.result_spooling import DEFAULT_SPOOL_ROW_THRESHOLD
from mcp_hwc.workflows.lts_workflow import query_lts_logs

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP


def lts_query_logs(
    log_group_id: str | None = None,
    log_group_name: str | None = None,
    log_stream_id: str | None = None,
    log_stream_name: str | None = None,
    start_time: str | int | None = None,
    end_time: str | int | None = None,
    keywords: str | None = None,
    labels: dict[str, str] | None = None,
    query: str | None = None,
    analysis_query: bool = False,
    sql_expression: str | None = None,
    limit: int = 100,
    is_desc: bool = True,
    highlight: bool = False,
    original_content: bool = False,
    contains_text: str | None = None,
    regex: str | None = None,
    region: str | None = None,
    project_id: str | None = None,
    endpoint: str | None = None,
    api_version: str | None = None,
    spool_bucket: str | None = None,
    spool_region: str | None = None,
    spool_threshold: int = DEFAULT_SPOOL_ROW_THRESHOLD,
) -> dict[str, object]:
    """Resolve LTS log groups or streams by name and query filtered logs. Requires log_group_id or log_group_name; call list_log_groups first if you only have the cluster or resource name.

    If the result has more than spool_threshold rows (default 50), the full result is uploaded to
    OBS as JSON and a 10-row Markdown preview is returned instead. Pass spool_bucket (or set the
    MCP_HWC_SPOOL_BUCKET env var) to enable this for large results."""
    resolved_bucket = spool_bucket or os.environ.get("MCP_HWC_SPOOL_BUCKET")
    resolved_spool_region = spool_region or os.environ.get("MCP_HWC_SPOOL_REGION")
    return service_factory._run_tool_call(
        lambda: query_lts_logs(
            service_factory.get_resolved_sdk_service(
                "lts",
                api_version=api_version,
                region=region,
                project_id=project_id,
                endpoint=endpoint,
            ),
            log_group_id=log_group_id,
            log_group_name=log_group_name,
            log_stream_id=log_stream_id,
            log_stream_name=log_stream_name,
            start_time=start_time,
            end_time=end_time,
            keywords=keywords,
            labels=labels,
            query=query,
            analysis_query=analysis_query,
            sql_expression=sql_expression,
            limit=limit,
            is_desc=is_desc,
            highlight=highlight,
            original_content=original_content,
            contains_text=contains_text,
            regex=regex,
            obs_service_factory=service_factory.get_obs_service,
            spool_bucket=resolved_bucket,
            spool_region=resolved_spool_region,
            spool_threshold=spool_threshold,
        )
    )


def register_observability_tools(mcp: FastMCP) -> None:
    mcp.tool()(lts_query_logs)
