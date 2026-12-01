from __future__ import annotations

import os
from typing import Annotated, Literal

from mcp.types import ToolAnnotations
from pydantic import Field

from mcp_hwc.core import service_factory
from mcp_hwc.core.result_spooling import DEFAULT_SPOOL_ROW_THRESHOLD
from mcp_hwc.core.tool_registry import ToolRegistry, parse_read_only_flag
from mcp_hwc.schemas.outputs import MrsClustersOutput, MrsExecOutput, MrsJobOutput, MrsSqlOutput
from mcp_hwc.workflows import mrs as mrs_workflow

_RO_CLOUD = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True
)
_WRITE_CLOUD = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True
)
_DESTRUCTIVE_CLOUD = ToolAnnotations(
    readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=True
)


def mrs_list_clusters(
    region: Annotated[str, Field(description="Region code or alias.")],
    state: Annotated[str | None, Field(description="Optional cluster state filter.")] = None,
) -> MrsClustersOutput:
    """List MRS clusters in a region with components and security mode."""
    result = service_factory._run_tool_call(
        lambda: {
            "region": region,
            **mrs_workflow.list_clusters(
                service_factory=service_factory.get_sdk_service,
                region=region,
                state=state,
            ),
        }
    )
    return MrsClustersOutput.model_validate(result)


def mrs_run_sql(
    cluster: Annotated[str, Field(description="MRS cluster name or ID.")],
    sql: Annotated[str, Field(description="SQL statement to execute.")],
    region: Annotated[str, Field(description="Region code or alias.")],
    engine: Annotated[
        Literal["hive", "spark", "presto"],
        Field(description="SQL query engine."),
    ] = "hive",
    database: Annotated[str | None, Field(description="Target database name.")] = None,
    wait: Annotated[bool, Field(description="Wait for query completion.")] = True,
    timeout_s: Annotated[int, Field(description="Query timeout in seconds.", ge=1)] = 300,
) -> MrsSqlOutput:
    """Execute Hive, Spark, or Presto SQL on an MRS cluster via API."""
    is_ro = parse_read_only_flag(os.getenv("MCP_HWC_READ_ONLY"))
    resolved_bucket = None if is_ro else os.environ.get("MCP_HWC_SPOOL_BUCKET")
    resolved_spool_region = None if is_ro else os.environ.get("MCP_HWC_SPOOL_REGION")
    result = service_factory._run_tool_call(
        lambda: mrs_workflow.run_sql(
            service_factory=service_factory.get_sdk_service,
            cluster=cluster,
            sql=sql,
            engine=engine,
            region=region,
            database=database,
            wait=wait,
            timeout_s=timeout_s,
            obs_service_factory=None if is_ro else service_factory.get_obs_service,
            spool_bucket=resolved_bucket,
            spool_region=resolved_spool_region,
            spool_threshold=DEFAULT_SPOOL_ROW_THRESHOLD,
        )
    )
    return MrsSqlOutput.model_validate(result)


def mrs_submit_job(
    cluster: Annotated[str, Field(description="MRS cluster name or ID.")],
    job_type: Annotated[
        Literal["MapReduce", "SparkSubmit", "SparkSql", "HiveSql", "HiveScript", "Flink"],
        Field(description="MRS job type."),
    ],
    region: Annotated[str, Field(description="Region code or alias.")],
    job_name: Annotated[str | None, Field(description="Optional job name.")] = None,
    arguments: Annotated[list[str] | None, Field(description="Job CLI arguments.")] = None,
    properties: Annotated[dict[str, str] | None, Field(description="Job properties map.")] = None,
    wait: Annotated[bool, Field(description="Wait until job finishes.")] = False,
    timeout_s: Annotated[int, Field(description="Wait timeout in seconds.", ge=1)] = 1800,
) -> MrsJobOutput:
    """Submit a MapReduce, Spark, Hive, or Flink job to an MRS cluster."""
    result = service_factory._run_tool_call(
        lambda: mrs_workflow.submit_job(
            service_factory=service_factory.get_sdk_service,
            cluster=cluster,
            job_type=job_type,
            job_name=job_name,
            arguments=arguments,
            properties=properties,
            region=region,
            wait=wait,
            timeout_s=timeout_s,
        )
    )
    return MrsJobOutput.model_validate(result)


def mrs_exec_node(
    cluster: Annotated[str, Field(description="MRS cluster name or ID.")],
    command: Annotated[str, Field(description="Shell command to execute on master node.")],
    region: Annotated[str, Field(description="Region code or alias.")],
    username: Annotated[str | None, Field(description="SSH username (or MRS_SSH_USER).")] = None,
    private_key_path: Annotated[
        str | None,
        Field(description="SSH private key path (or MRS_SSH_KEY)."),
    ] = None,
    host: Annotated[str | None, Field(description="Explicit master node IP override.")] = None,
    command_timeout: Annotated[int, Field(description="Command timeout in seconds.", ge=1)] = 300,
) -> MrsExecOutput:
    """Run a shell command on an MRS master node over SSH."""
    result = service_factory._run_tool_call(
        lambda: mrs_workflow.node_execute(
            service_factory=service_factory.get_sdk_service,
            ssh_service=service_factory.get_ssh_service(),
            cluster=cluster,
            command=command,
            region=region,
            username=username,
            private_key_path=private_key_path,
            host=host,
            command_timeout=command_timeout,
        )
    )
    return MrsExecOutput.model_validate(result)


def mrs_run_component(
    cluster: Annotated[str, Field(description="MRS cluster name or ID.")],
    component: Annotated[
        Literal["hdfs", "yarn", "hive", "spark", "kafka", "hbase", "clickhouse", "flink"],
        Field(description="MRS big-data component CLI."),
    ],
    command: Annotated[str, Field(description="Subcommand/arguments passed to the component CLI.")],
    region: Annotated[str, Field(description="Region code or alias.")],
    username: Annotated[str | None, Field(description="SSH username (or MRS_SSH_USER).")] = None,
    private_key_path: Annotated[
        str | None,
        Field(description="SSH private key path (or MRS_SSH_KEY)."),
    ] = None,
    host: Annotated[str | None, Field(description="Explicit master node IP override.")] = None,
    command_timeout: Annotated[int, Field(description="Command timeout in seconds.", ge=1)] = 300,
) -> MrsExecOutput:
    """Run an MRS component CLI (hdfs, yarn, hive, spark, etc.) over SSH."""
    result = service_factory._run_tool_call(
        lambda: mrs_workflow.component_cli(
            service_factory=service_factory.get_sdk_service,
            ssh_service=service_factory.get_ssh_service(),
            cluster=cluster,
            component=component,
            command=command,
            region=region,
            username=username,
            private_key_path=private_key_path,
            host=host,
            command_timeout=command_timeout,
        )
    )
    return MrsExecOutput.model_validate(result)


def register_mrs_tools(registry: ToolRegistry) -> None:
    registry.tool(
        "bigdata",
        name="mrs_list_clusters",
        title="List MRS Clusters",
        annotations=_RO_CLOUD,
    )(mrs_list_clusters)
    registry.tool(
        "bigdata",
        name="mrs_run_sql",
        title="Run MRS SQL",
        annotations=_DESTRUCTIVE_CLOUD,
    )(mrs_run_sql)
    registry.tool(
        "bigdata",
        name="mrs_submit_job",
        title="Submit MRS Job",
        annotations=_WRITE_CLOUD,
    )(mrs_submit_job)
    registry.tool(
        "bigdata",
        name="mrs_exec_node",
        title="Execute on MRS Node",
        annotations=_DESTRUCTIVE_CLOUD,
    )(mrs_exec_node)
    registry.tool(
        "bigdata",
        name="mrs_run_component",
        title="Run MRS Component CLI",
        annotations=_DESTRUCTIVE_CLOUD,
    )(mrs_run_component)
