from __future__ import annotations

import os
import re
from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from mcp_hwc.core import service_factory
from mcp_hwc.core.result_spooling import DEFAULT_SPOOL_ROW_THRESHOLD
from mcp_hwc.core.tool_registry import ToolRegistry, parse_read_only_flag
from mcp_hwc.schemas.outputs import LogsQueryOutput
from mcp_hwc.workflows.lts_workflow import query_lts_logs

_RO_CLOUD = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True
)
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)


def _query_logs_impl(
    *,
    log_group: str,
    log_stream: str | None,
    region: str | None,
    start_time: str | None,
    end_time: str | None,
    keywords: str | None,
    query: str | None,
    contains_text: str | None,
    regex: str | None,
    limit: int,
    force_read_only: bool,
) -> LogsQueryOutput:
    effective_ro = force_read_only or parse_read_only_flag(os.getenv("MCP_HWC_READ_ONLY"))
    resolved_bucket = None if effective_ro else os.environ.get("MCP_HWC_SPOOL_BUCKET")
    resolved_spool_region = None if effective_ro else os.environ.get("MCP_HWC_SPOOL_REGION")

    group_text = log_group.strip()
    log_group_id = group_text if _UUID_RE.match(group_text) else None
    log_group_name = None if log_group_id else group_text

    stream_text = log_stream.strip() if log_stream else None
    log_stream_id = stream_text if stream_text and _UUID_RE.match(stream_text) else None
    log_stream_name = None if log_stream_id else stream_text

    is_analysis = bool(query and "|" in query)
    result = service_factory._run_tool_call(
        lambda: query_lts_logs(
            service_factory.get_resolved_sdk_service("lts", region=region),
            log_group_id=log_group_id,
            log_group_name=log_group_name,
            log_stream_id=log_stream_id,
            log_stream_name=log_stream_name,
            start_time=start_time,
            end_time=end_time,
            keywords=keywords,
            query=query,
            analysis_query=is_analysis,
            limit=limit,
            contains_text=contains_text,
            regex=regex,
            obs_service_factory=None if effective_ro else service_factory.get_obs_service,
            spool_bucket=resolved_bucket,
            spool_region=resolved_spool_region,
            spool_threshold=DEFAULT_SPOOL_ROW_THRESHOLD,
        )
    )
    return LogsQueryOutput.model_validate(result)


def lts_query_logs(
    log_group: Annotated[
        str,
        Field(description="LTS log group name or UUID."),
    ],
    log_stream: Annotated[
        str | None,
        Field(description="LTS log stream name or UUID."),
    ] = None,
    region: Annotated[
        str | None,
        Field(description="Region code or alias (e.g. sa-brazil-1, sao paulo)."),
    ] = None,
    start_time: Annotated[
        str | None,
        Field(description="Start time (ISO-8601 or epoch; default 1h ago)."),
    ] = None,
    end_time: Annotated[
        str | None,
        Field(description="End time (ISO-8601 or epoch; default now)."),
    ] = None,
    keywords: Annotated[
        str | None,
        Field(description="Full-text keyword filter."),
    ] = None,
    query: Annotated[
        str | None,
        Field(description="LTS search or pipe analysis query (e.g. * | select count(*))."),
    ] = None,
    contains_text: Annotated[
        str | None,
        Field(description="Client-side case-insensitive substring filter."),
    ] = None,
    regex: Annotated[
        str | None,
        Field(description="Client-side regex filter."),
    ] = None,
    limit: Annotated[
        int,
        Field(description="Max log entries to return (1-500).", ge=1, le=500),
    ] = 100,
) -> LogsQueryOutput:
    """Query Huawei Cloud LTS logs by group/stream name or UUID."""
    return _query_logs_impl(
        log_group=log_group,
        log_stream=log_stream,
        region=region,
        start_time=start_time,
        end_time=end_time,
        keywords=keywords,
        query=query,
        contains_text=contains_text,
        regex=regex,
        limit=limit,
        force_read_only=False,
    )


def register_observability_tools(
    registry: ToolRegistry,
    *,
    read_only: bool = False,
) -> None:
    def _lts_query_logs_bound(
        log_group: Annotated[str, Field(description="Log group name or UUID.")],
        log_stream: Annotated[str | None, Field(description="Log stream name or UUID.")] = None,
        region: Annotated[str | None, Field(description="Region code or alias.")] = None,
        start_time: Annotated[str | None, Field(description="Start (ISO-8601/epoch; default 1h ago).")] = None,
        end_time: Annotated[str | None, Field(description="End (ISO-8601/epoch; default now).")] = None,
        keywords: Annotated[str | None, Field(description="Keyword filter.")] = None,
        query: Annotated[str | None, Field(description="LTS search or pipe query.")] = None,
        contains_text: Annotated[str | None, Field(description="Client substring filter.")] = None,
        regex: Annotated[str | None, Field(description="Client regex filter.")] = None,
        limit: Annotated[int, Field(description="Max logs (1-500).", ge=1, le=500)] = 100,
    ) -> LogsQueryOutput:
        """Query Huawei Cloud LTS logs by group/stream name or UUID."""
        return _query_logs_impl(
            log_group=log_group,
            log_stream=log_stream,
            region=region,
            start_time=start_time,
            end_time=end_time,
            keywords=keywords,
            query=query,
            contains_text=contains_text,
            regex=regex,
            limit=limit,
            force_read_only=read_only,
        )

    registry.tool(
        "observability",
        name="lts_query_logs",
        title="Query LTS Logs",
        annotations=_RO_CLOUD,
    )(_lts_query_logs_bound)
