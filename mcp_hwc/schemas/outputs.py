from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

__all__ = [
    "ApiCallOutput",
    "BucketListOutput",
    "BucketMutationOutput",
    "FlavorListOutput",
    "FunctionDeployOutput",
    "K8sExecOutput",
    "K8sLogsOutput",
    "K8sResourceOutput",
    "KubeconfigOutput",
    "LogsQueryOutput",
    "MrsClustersOutput",
    "MrsExecOutput",
    "MrsJobOutput",
    "MrsSqlOutput",
    "ObjectDownloadOutput",
    "ObjectGetOutput",
    "ObjectListOutput",
    "ObjectMutationOutput",
    "OperationDescribeOutput",
    "OperationListOutput",
    "PricingQuoteDetailOutput",
    "PricingQuoteListOutput",
    "PricingQuoteOutput",
    "PricingSpecsOutput",
    "ProfileListOutput",
    "ProfileSwitchOutput",
    "ServiceListOutput",
    "SfsShareOutput",
    "SshExecOutput",
    "SshTransferOutput",
    "SwrPushOutput",
    "VmCreateOutput",
    "WaitConditionOutput",
]


# --- account ---


class ProfileListOutput(BaseModel):
    """Output for listing Huawei Cloud credential profiles."""

    active: str | None = None
    profiles: list[dict[str, object]]


class ProfileSwitchOutput(BaseModel):
    """Output for switching the active credential profile."""

    profile: str
    access_key: str | None = None
    region: str | None = None


# --- api ---


class ServiceListOutput(BaseModel):
    """Output for listing supported Huawei Cloud services."""

    total_count: int
    returned_count: int | None = None
    services: list[dict[str, object]]


class OperationListOutput(BaseModel):
    """Output for listing operations of a Huawei Cloud service."""

    service: str
    api_version: str
    total_count: int
    summary: dict[str, int]
    operations: list[dict[str, str]]


class OperationDescribeOutput(BaseModel):
    """Output for describing a single Huawei Cloud SDK operation."""

    service: str
    api_version: str
    operation: str
    http_method: str
    access_level: Literal["read", "write", "destructive"]
    recommended_tool: Literal["api_read", "api_write"]
    dense_signature: str
    request_schema: dict[str, object] | None = None
    request_template: dict[str, object] | None = None


class ApiCallOutput(BaseModel):
    """Output for executing a Huawei Cloud API read or write call."""

    service: str
    operation: str
    region: str | None = None
    response: object
    truncated: dict[str, object] | None = None


class WaitConditionOutput(BaseModel):
    """Output for polling a Huawei Cloud operation until a condition matches."""

    service: str
    operation: str
    region: str | None = None
    response_path: str
    matched: bool
    attempts: int | None = None
    elapsed_seconds: float | None = None
    value: object = None
    truncated: dict[str, object] | None = None


# --- compute ---


class FlavorListOutput(BaseModel):
    """Output for listing ECS flavors in a region."""

    region: str
    flavors: list[dict[str, object]]


class VmCreateOutput(BaseModel):
    """Output for creating an ECS virtual machine."""

    region: str
    name: str
    created: bool
    waited: bool
    job_id: str | None = None
    server_ids: list[str] = Field(default_factory=list)
    selected: dict[str, object] = Field(default_factory=dict)
    server: dict[str, object] | None = None
    warnings: list[str] = Field(default_factory=list)


# --- storage ---


class BucketListOutput(BaseModel):
    """Output for listing OBS buckets."""

    bucket_count: int
    buckets: list[dict[str, object]]


class BucketMutationOutput(BaseModel):
    """Output for creating or deleting an OBS bucket or object."""

    bucket: str
    key: str | None = None
    region: str | None = None
    created: bool | None = None
    deleted: bool | None = None


class ObjectListOutput(BaseModel):
    """Output for listing objects in an OBS bucket."""

    bucket: str
    region: str | None = None
    objects: list[dict[str, object]]
    is_truncated: bool = False
    next_marker: str | None = None


class ObjectGetOutput(BaseModel):
    """Output for reading an OBS object's content or metadata."""

    bucket: str
    key: str
    content: str | None = None
    content_length: int | None = None


class ObjectMutationOutput(BaseModel):
    """Output for uploading an OBS object."""

    bucket: str
    key: str
    size_bytes: int | None = None
    uploaded: bool = True


class ObjectDownloadOutput(BaseModel):
    """Output for downloading an OBS object to a local file."""

    bucket: str
    key: str
    destination_path: str
    size_bytes: int | None = None
    downloaded: bool = True


# --- observability ---


class LogsQueryOutput(BaseModel):
    """Output for querying LTS log streams."""

    log_group_id: str
    log_stream_id: str
    matched_count: int
    total_rows: int
    spooled: bool
    logs: list[object] | None = None
    preview: str | None = None
    obs_location: str | None = None


# --- kubernetes ---


class KubeconfigOutput(BaseModel):
    """Output for retrieving and writing a CCE cluster kubeconfig."""

    cluster_id: str
    region: str
    kubeconfig_path: str
    current_context: str | None = None
    expires_in_days: int
    written: bool = True


class K8sResourceOutput(BaseModel):
    """Output for applying, querying, or deleting Kubernetes/Helm resources."""

    backend: str
    exit_status: int
    resource_type: str = "kubernetes"
    resource: str | None = None
    namespace: str | None = None
    applied: bool | None = None
    wait_satisfied: bool | None = None
    parsed_output: object = None
    stdout: str | None = None
    truncated: dict[str, object] | None = None


class K8sLogsOutput(BaseModel):
    """Output for fetching Kubernetes pod or workload logs."""

    backend: str
    exit_status: int
    resource: str
    namespace: str | None = None
    container: str | None = None
    logs: str


class K8sExecOutput(BaseModel):
    """Output for executing a command in a Kubernetes pod."""

    backend: str
    exit_status: int
    pod: str
    namespace: str
    container: str | None = None
    stdout: str
    stderr: str


# --- containers ---


class SwrPushOutput(BaseModel):
    """Output for pushing a container image to SWR."""

    service: str = "swr"
    region: str | None = None
    registry: str
    namespace: str
    repository: str
    tag: str
    target_image: str
    pushed: bool = True


# --- serverless ---


class FunctionDeployOutput(BaseModel):
    """Output for deploying local source code to FunctionGraph."""

    service: str = "functiongraph"
    region: str | None = None
    source_path: str
    code_filename: str
    archive_size_bytes: int
    response: dict[str, object] = Field(default_factory=dict)


# --- bigdata ---


class MrsClustersOutput(BaseModel):
    """Output for listing MRS clusters."""

    region: str
    clusters: list[dict[str, object]]
    count: int


class MrsSqlOutput(BaseModel):
    """Output for executing SQL queries on an MRS cluster."""

    cluster_id: str | None = None
    sql_id: str | None = None
    status: str | None = None
    result_location: str | None = None
    message: str | None = None
    rows: list[object] | None = None
    total_rows: int = 0
    spooled: bool = False
    preview: str | None = None
    obs_location: str | None = None
    spool_hint: str | None = None


class MrsJobOutput(BaseModel):
    """Output for submitting or checking an MRS job."""

    cluster_id: str | None = None
    job_id: str | None = None
    job_type: str
    job_state: str | None = None
    job_result: str | None = None
    tracking_url: str | None = None


class MrsExecOutput(BaseModel):
    """Output for executing a command on an MRS cluster node."""

    cluster_id: str | None = None
    host: str
    exit_status: int
    stdout: str
    stderr: str


# --- pricing ---


class PricingSpecsOutput(BaseModel):
    """Output for listing pricing specifications."""

    service: str
    region: str | None = None
    specs: list[dict[str, object]]
    count: int
    source: str | None = None


class PricingQuoteOutput(BaseModel):
    """Output for creating or updating a pricing quote."""

    quote_id: str
    text: str
    items: list[dict[str, object]]
    total_monthly: float
    total_annual: float
    currency: str
    created_at: str


class PricingQuoteListOutput(BaseModel):
    """Output for listing saved pricing quotes."""

    quotes: list[dict[str, object]]


class PricingQuoteDetailOutput(BaseModel):
    """Output for retrieving or sharing a pricing quote."""

    quote_id: str
    format: str
    text: str | None = None
    content: str | None = None
    share_url: str | None = None
    method: str | None = None
    services: list[str] | None = None
    items: list[dict[str, object]] | None = None
    total_monthly: float | None = None
    total_annual: float | None = None
    currency: str | None = None
    note: str | None = None


# --- sfs ---


class SfsShareOutput(BaseModel):
    """Output for provisioning and mounting an SFS share."""

    region: str
    share: dict[str, object]
    access_vm: dict[str, object]
    proof: dict[str, object]


# --- ssh ---


class SshExecOutput(BaseModel):
    """Output for executing a remote command over SSH."""

    host: str
    port: int
    username: str
    command: str
    exit_status: int
    stdout: str
    stderr: str


class SshTransferOutput(BaseModel):
    """Output for transferring a file over SSH/SFTP."""

    host: str
    port: int
    username: str
    local_path: str
    remote_path: str
    size_bytes: int | None = None
    transferred: bool = True
