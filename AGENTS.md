# Agent Notes

## Versioning

Every change to this project must bump `version` in `pyproject.toml`, following [Semantic Versioning](https://semver.org/) (`MAJOR.MINOR.PATCH`):

- **MAJOR**: incompatible/breaking changes (e.g. removing or renaming a tool, changing a tool's required parameters).
- **MINOR**: backwards-compatible new functionality (e.g. a new tool, a new optional parameter).
- **PATCH**: backwards-compatible bug fixes and internal cleanup with no interface change.

While the project is pre-1.0 (`0.x.y`), breaking changes are expected and bump MINOR instead of MAJOR, per SemVer's pre-1.0 convention.

## Credentials, Profiles & Discovery

- Required environment variables: `HWC_AK` and `HWC_SK` (or a named profile via `account_list_profiles` and `account_switch_profile` in the `account` toolset).
- Optional credential environment variable: `HWC_SECURITY_TOKEN` for temporary credentials.
- Do not require users to set `HWC_REGION`, `HWC_PROJECT_ID`, `HWC_ECS_*`, `HWC_RDS_*`, or `HWC_OBS_*` in normal agent flows.
- Region should come from user input, tool call arguments, request payloads, or endpoint inference. Common human region aliases such as `santiago` and `sao paulo` are normalized to Huawei region codes automatically.
- `project_id` is resolved automatically by the Huawei SDK through IAM when the region is known; if ambiguous, pass an explicit `project_id` tool argument rather than asking for an environment variable.
- For IAM and other global-account flows, prefer automatic region-based domain discovery first; fall back to an explicit `domain_id` tool argument only when needed.

## Toolsets & Read-Only Mode (0.6.0)

- All toolsets are enabled by default (39 tools). `MCP_HWC_TOOLSETS` / `--toolsets` only narrow the catalog.
- `MCP_HWC_TOOLSETS=default` selects the slim core catalog (`account`, `api`, `compute`, `storage`, `observability`; 18 tools). The remaining toolsets are `kubernetes`, `containers`, `serverless`, `bigdata`, `pricing`, `sfs`, `ssh`.
- Read-only mode (`MCP_HWC_READ_ONLY=1` or `--read-only`) exposes only read-only tools and skips OBS spooling in `lts_query_logs` / `mrs_run_sql`.
- `MCP_HWC_ENABLE_SERVICE_TOOLS`, `postgres_execute_sql`, `helm_action`, and `huaweicloud_resolve_defaults` were removed; per-service `*_list_operations`, `*_describe_operation`, and `*_call_operation` tools no longer exist.

## Output Size (0.7.0)

- Every tool that returns variable-length data is bounded by `mcp_hwc/core/output_limits.py`: 20,000 chars by default, `MCP_HWC_MAX_OUTPUT_CHARS` to change it, `max_output_chars` per call (ceiling 1,000,000). There is no "unlimited" value on purpose.
- Text (`ssh_*`, `k8s_get_logs`, `k8s_exec_pod`) is cut in the middle with `truncate_text`. Structured data goes through `compact_to_budget`, which binary-searches the largest list cap that fits. Kubernetes JSON uses `strip_empty=False` because `emptyDir: {}` is meaningful.
- Truncation is reported in a `truncated` field on the output model. Pydantic drops fields a model does not declare, so any new response metadata must be added to the output model in `mcp_hwc/schemas/outputs.py` or the client never sees it.
- `api_read`/`api_write` `fields` accepts plain names or dotted paths, and raises when nothing matches.

## Safety & Defaults

- Assume the user wants the least-input path, EXCEPT confirm with the user before creating billed resources (EIPs, VMs, DBs, backups, KMS/CBR), opening network ingress (SSH CIDRs), or running destructive operations when unrequested or ambiguous.
- When the user gives a vague provisioning request, read the `hwc://defaults` / `hwc://defaults/{service}` MCP Resources first instead of the removed `huaweicloud_resolve_defaults` tool.

## Workflow & SDK Tools

- **Generic SDK reflection (`api` toolset)**: Prefer dedicated workflow tools first. For any of the 194 SDK services (including IAM, networking such as `vpc`/`nat`/`dns`/`er`/`vpn`/`dc`/`geip`/`ga`/`vpcep`/`cc`/`esw`/`apig`/`cdn`/`elb`/`eip`, and databases such as RDS/DWS/CloudTable/GaussDB/TaurusDB/`gaussdb_nosql`/DDS/DCS/DDM/DAS/DMS/DRS), use `api_list_services`, `api_list_operations` (also returns read/write operation summary counts), `api_describe_operation`, `api_read` (fail-closed read-only), `api_write` (mutating/destructive), and `api_wait_condition`.
- **Compute (`compute` toolset)**: Use `ecs_create_vm` (`public_access=False` by default, never auto-opens `0.0.0.0/0` SSH without explicit `ssh_cidr`) and `ecs_list_flavors`.
- **Storage (`storage` toolset)**: Use `obs_list_buckets`, `obs_create_bucket`, `obs_list_objects`, `obs_get_object`, `obs_put_object` (use `source_path` for local files), `obs_download_object`, and `obs_delete_resource`. Prefer bucket-region discovery or explicit `region` arguments instead of extra environment variables.
- **Observability (`observability` toolset)**: Use `lts_query_logs` to resolve log groups/streams by name and filter log output in one step.
- **Profiles (`account` toolset)**: Use `account_list_profiles` and `account_switch_profile`.
- **Kubernetes (`kubernetes` toolset)**: Use `cce_create_kubeconfig`, `cce_wait_resource`, `k8s_get_resource`, `k8s_apply_manifest`, `k8s_get_logs`, and `k8s_exec_pod` (`execution_backend="auto"` via `MCP_HWC_CLI_BACKEND`, preferring local binaries and falling back to a containerized runner).
- **Containers & Serverless**: Use `swr_push_image` (`containers` toolset) to push images to SWR, and `functiongraph_deploy_function` (`serverless` toolset) to deploy FunctionGraph code from local files.
- **SFS (`sfs` toolset)**: Use `sfs_create_share` (`return_password=False` by default, backed by SFS Turbo SDK).
- **SSH (`ssh` toolset)**: Use `ssh_exec_command`, `ssh_upload_file`, and `ssh_download_file` (`allow_unknown_host=False` by default) to configure SSH-capable compute, transfer files, and validate services.

## Service Registry & SDK Architecture

- Every service SDK in Huawei's `huaweicloudsdkall` bundle is registered (194 services). Hand-curated specs live in `SERVICE_SPECS` in `mcp_hwc/core/sdk_service.py`; the rest are generated rows in `mcp_hwc/core/extended_services.py`, checked against the installed SDK by `tests/test_service_specs_contract.py`. When Huawei publishes a new service SDK, add the dependency and a row there. Take the credential scope from the SDK client's `new_builder` credential type, not from guesses. The new-style OBS SDK is registered as `obs_sdk` so it does not shadow the `obs_*` workflow tools.
- Global services (CDN, Organizations, Cloud Connect, Config/RMS, EPS, TMS, ...) resolve to their single region-free host for regions the SDK does not list, preferring the `-intl` host outside China. `koomessage` and `oroas` are China-only and raise a clear error elsewhere.
- `modelarts_studio` and `maas` share the MaStudio SDK surface, `sfs_create_share` / `sfs` is backed by the SFS Turbo SDK surface, `taurusdb` is backed by the GaussDB SDK surface, `geminidb` resolves to `gaussdb_nosql`, `vbs` resolves to `cbr`, and `dms` complements `kafka`, `rabbitmq`, and `rocketmq`.
- CodeArts is split across `codearts_artifact`, `codearts_build`, `codearts_check`, `codearts_deploy`, `codearts_pipeline`, `codearts_repo`, and `codehub` because Huawei publishes separate SDK families.
- Observability and governance coverage includes `apm`, `aom`, `lts`, `ces`, `cts`, `config`, and `organizations`.
- Security coverage includes `cfw`, `waf`, `aad`, `antiddos`, `cgs`, `cbh`, and `secmaster`.
