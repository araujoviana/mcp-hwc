<img src="docs/assets/logo.png" alt="mcp-hwc logo" width="80" height="80">

# mcp-hwc

Control **Huawei Cloud** directly from your AI assistant.

`mcp-hwc` is a Model Context Protocol (MCP) server that connects tools like Claude Code or OpenCode to Huawei Cloud across **194 Huawei Cloud SDK services** and **16,831 API operations**. Provision VMs, manage Kubernetes, deploy serverless code, query logs, or inspect pricing using natural language.

> ⚠️ **Resource Warning:** Operations create real, billable cloud resources. Review planned actions before approving tool execution.

---

## Quick Start

### Prerequisites
- Python 3.13+ and [uv](https://docs.astral.sh/uv/)
- Huawei Cloud credentials (`HWC_AK` and `HWC_SK` from *My Credentials → Access Keys*)

### 1. Install & Configure

```bash
git clone https://github.com/araujoviana/mcp-hwc && cd mcp-hwc
uv sync --dev

cp .env.example .env
# Edit .env with your HWC_AK and HWC_SK
```

### 2. Connect to Your Assistant

You can generate an assistant configuration snippet with `uv --directory /path/to/mcp-hwc run mcp-hwc --generate-config`, or configure manually:

**Claude Code**
```bash
claude mcp add hwc -- uv --directory /path/to/mcp-hwc run mcp-hwc
```

**OpenCode** (add to `~/.config/opencode/opencode.jsonc` or `.opencode/opencode.json`):
```json
"mcp": {
  "hwc": {
    "type": "local",
    "command": ["uv", "--directory", "/path/to/mcp-hwc", "run", "mcp-hwc"],
    "enabled": true
  }
}
```

---

## Configuration

### Environment Variables

Set in `.env` (or the path in `MCP_HWC_ENV_FILE`) or export in your shell:

| Variable | Required | Description |
| :--- | :---: | :--- |
| `HWC_AK` | **Yes** | Access Key ID. |
| `HWC_SK` | **Yes** | Secret Access Key. |
| `HWC_SECURITY_TOKEN` | No | Temporary security token (if using STS/IAM). |
| `HWC_REGION` | No | Default region (e.g. `sa-brazil-1`, `la-south-2`). Auto-inferred if omitted. |
| `HWC_PROJECT_ID` | No | Resolved automatically via IAM when region is known. |
| `MCP_HWC_TOOLSETS` | No | Comma-separated toolsets to expose (`default`, `all`, or specific names). Defaults to `default`. |
| `MCP_HWC_READ_ONLY` | No | Set to `1`, `true`, or `yes` to expose read-only tools only (reduces `default` from 18 to 11 tools and disables OBS result spooling). |
| `MCP_HWC_ENV_FILE` | No | Custom path to the `.env` configuration file. |
| `MCP_HWC_CLI_BACKEND` | No | Backend for CLI-wrapped tools (`auto`, `local`, or `container`). |
| `MCP_HWC_KUBECTL_IMAGE` | No | Container image override used for containerized `kubectl` execution. |
| `MCP_HWC_KNOWN_HOSTS` | No | Custom `known_hosts` file path for SSH host key verification. |
| `MCP_HWC_SPOOL_BUCKET` | No | OBS bucket name for spooling large responses. |
| `MCP_HWC_SPOOL_REGION` | No | Region of the OBS spool bucket. |

> **Removed in 0.5.0:** `MCP_HWC_ENABLE_SERVICE_TOOLS` has been removed. All 194 SDK services are accessed through the generic `api_*` tools (`api_list_operations`, `api_describe_operation`, `api_read`, `api_write`).

### CLI Flags

- `--generate-config`: Print MCP client configuration snippets and exit.
- `--toolsets <list>`: Override `MCP_HWC_TOOLSETS` (e.g. `--toolsets default,kubernetes,ssh` or `--toolsets all`).
- `--read-only`: Enable read-only mode (equivalent to `MCP_HWC_READ_ONLY=1`).

### Multi-Account Profiles
Create profile files alongside `.env` (e.g. `.env.work`, `.env.personal`):
- Switch in chat: *"Switch to my work account"* (calls `account_switch_profile("work")`)
- Inspect active accounts: *"Which account is active?"* (calls `account_list_profiles`)

---

## Example Prompts

- **Compute**: *"Create an Ubuntu VM in São Paulo that I can SSH into"*
- **Serverless** *(opt-in `serverless`)*: *"Deploy this directory as a FunctionGraph function"*
- **Containers** *(opt-in `containers`)*: *"Push local image `my-app:v1` to SWR"*
- **Kubernetes** *(opt-in `kubernetes`)*: *"Get kubeconfig for my CCE cluster and list failing pods"*
- **Observability**: *"Query LTS logs for error traces in the last hour"*
- **Big Data** *(opt-in `bigdata`)*: *"Run `SHOW DATABASES` in Hive on MRS cluster `analytics`"*
- **Storage**: *"Upload this file to bucket `my-data` and get a signed URL"*
- **Pricing** *(opt-in `pricing`)*: *"Estimate monthly cost for a c6.large.2 ECS with 100GB SSD in Santiago"*

---

## Architecture & Toolsets

To keep context windows small and token costs low, `mcp-hwc` ships a **default catalog of 18 tools across 5 toolsets (< 6,000 tokens)** while supporting **21 opt-in tools across 7 additional toolsets** (**39 tools total** with `MCP_HWC_TOOLSETS=all`), backed by generic SDK reflection across **194 services** and **16,831 API operations**.

### Default Toolsets (`MCP_HWC_TOOLSETS=default`, 18 tools)

| Toolset | Count | Tools |
| :--- | :---: | :--- |
| `account` | 2 | `account_list_profiles`, `account_switch_profile` |
| `api` | 6 | `api_list_services`, `api_list_operations`, `api_describe_operation`, `api_read`, `api_write`, `api_wait_condition` |
| `compute` | 2 | `ecs_list_flavors`, `ecs_create_vm` |
| `storage` | 7 | `obs_list_buckets`, `obs_create_bucket`, `obs_list_objects`, `obs_get_object`, `obs_put_object`, `obs_download_object`, `obs_delete_resource` |
| `observability` | 1 | `lts_query_logs` |

### Opt-in Toolsets (21 tools; 39 tools total with `all`)

| Toolset | Count | Tools |
| :--- | :---: | :--- |
| `kubernetes` | 6 | `cce_create_kubeconfig`, `cce_wait_resource`, `k8s_get_resource`, `k8s_apply_manifest`, `k8s_get_logs`, `k8s_exec_pod` |
| `containers` | 1 | `swr_push_image` |
| `serverless` | 1 | `functiongraph_deploy_function` |
| `bigdata` | 5 | `mrs_list_clusters`, `mrs_run_sql`, `mrs_submit_job`, `mrs_exec_node`, `mrs_run_component` |
| `pricing` | 4 | `pricing_discover_specs`, `pricing_create_quote`, `pricing_list_quotes`, `pricing_get_quote` |
| `sfs` | 1 | `sfs_create_share` |
| `ssh` | 3 | `ssh_exec_command`, `ssh_upload_file`, `ssh_download_file` |

### MCP Resources

Smart service defaults are exposed as MCP Resources rather than tools:
- `hwc://defaults` — Index of supported service defaults.
- `hwc://defaults/{service}` — Recommended defaults and provisioning profile for a given service.

---

## Safety & Read-Only Mode

- **Fail-closed `api_read`**: Allows verified `GET`/`HEAD` read operations plus a small audited `POST` allowlist; mutating `GET`/`POST` operations are blocked and redirected to `api_write`.
- **Safe defaults**:
  - `ecs_create_vm` defaults `public_access=False` and never opens `0.0.0.0/0` SSH automatically.
  - `sfs_create_share` defaults `return_password=False`.
  - `ssh_*` tools default `allow_unknown_host=False`.
- **Read-only mode (`MCP_HWC_READ_ONLY=1` / `--read-only`)**: Exposes read-only tools only (reducing the `default` catalog from 18 to 11 tools) and disables OBS result spooling.
- **Hardened CLI & container execution**: Masked passwords/tokens in CLI output, automated `docker logout`, and local or containerized `kubectl` execution via `MCP_HWC_CLI_BACKEND`.

---

## Development

```bash
uv run pytest          # Run unit tests
uv run ruff check .    # Lint and style checks
```

---

## Upgrading to 0.5.0

Highlights in 0.5.0:

- **MCP Python SDK v2 (`MCPServer`)**: Migrated server runtime to MCP Python SDK v2.
- **Schema annotations, structured outputs & refined descriptions**: Tools declare MCP annotations, structured output schemas, and tighter descriptions.
- **Composable toolsets**: Default catalog trimmed to 18 tools across 5 toolsets (< 6,000 tokens), with 7 opt-in toolsets (21 additional tools; 39 total with `all`).
- **Read-only mode & split `api_read` / `api_write`**: Fail-closed read execution and `--read-only` / `MCP_HWC_READ_ONLY=1` enforcement.

### 0.4.x → 0.5.0 Migration Table

| 0.4.x | 0.5.0 |
| :--- | :--- |
| `hwc_list_profiles` | `account_list_profiles` |
| `hwc_switch_profile` | `account_switch_profile` |
| `huaweicloud_list_services` | `api_list_services` |
| `huaweicloud_list_operations`, `huaweicloud_summarize_capabilities` | `api_list_operations` |
| `huaweicloud_describe_operation` | `api_describe_operation` |
| `huaweicloud_call_operation` | `api_read` / `api_write` |
| `huaweicloud_wait_for_condition` | `api_wait_condition` |
| `huaweicloud_resolve_defaults` | MCP Resource `hwc://defaults/{service}` (index `hwc://defaults`) |
| `ecs_list_compatible_flavors` | `ecs_list_flavors` |
| `obs_manage_bucket` | `obs_list_buckets`, `obs_create_bucket`, `obs_delete_resource` |
| `obs_manage_object` | `obs_list_objects`, `obs_get_object`, `obs_put_object`, `obs_delete_resource` |
| `obs_transfer` | `obs_put_object` (`source_path`), `obs_download_object` |
| `cce_get_kubeconfig` | `cce_create_kubeconfig` (`kubernetes`) |
| `cce_wait_for_resource` | `cce_wait_resource` (`kubernetes`) |
| `k8s_resource` | `k8s_get_resource`, `k8s_apply_manifest` (`kubernetes`) |
| `k8s_exec_logs` | `k8s_get_logs`, `k8s_exec_pod` (`kubernetes`) |
| `swr_upload_image` | `swr_push_image` (`containers`) |
| `functiongraph_deploy_code` | `functiongraph_deploy_function` (`serverless`) |
| `mrs_node_execute` / `mrs_component_cli` | `mrs_exec_node` / `mrs_run_component` (`bigdata`) |
| `price_catalog` | `pricing_discover_specs` (`pricing`) |
| `price_quote` | `pricing_create_quote`, `pricing_list_quotes`, `pricing_get_quote` (`pricing`) |
| `sfs_create_accessible_share` | `sfs_create_share` (`sfs`) |
| `ssh_execute`, `ssh_upload_file`, `ssh_download_file` | `ssh_exec_command`, `ssh_upload_file`, `ssh_download_file` (`ssh`) |
| `postgres_execute_sql` | Removed |
| `helm_action` | Removed (use `k8s_*` tools or local `helm` CLI) |
| `MCP_HWC_ENABLE_SERVICE_TOOLS` / `<service>_{list,describe,call}_operation` | Removed (use `api_list_operations`, `api_describe_operation`, `api_read`, `api_write`) |

## Upgrading to 0.4.0

Changes since 0.3.0:

- **Every Huawei Cloud service SDK is now registered** (194 services, up from 76). New
  services include `kps`, `eps`, `tms`, `bms`, `deh`, `modelarts`, `pangulargemodels`, `dli`,
  `dataartsstudio`, `hss`, `csms`, `ccm`, `sts`, `identitycenter`, `rfs`, `eg` and
  `servicestage`. Reach them through the generic `huaweicloud_*` tools; run
  `huaweicloud_list_services` for the full list. The new-style OBS SDK is registered as
  `obs_sdk`, so the `obs_*` workflow tools are unchanged.
- **Global services resolve the right endpoint in every region.** `cdn`, `organizations`,
  `cc`, `ga`, `geip`, `aad`, `ucs`, `config`, `tms`, `eps` and similar services now use their
  single global host (e.g. `https://cdn.myhuaweicloud.com`), preferring the `-intl` host outside
  China. Before, they failed in regions such as `la-south-2` or `sa-brazil-1`, and `config`
  pointed at a host that does not exist.
- **`cc` and `ucs` use global (domain-level) credentials**, as their SDKs require.
- **VPC `api_version="v3"` is available.** The default stays `v2`.
- **Operations whose request class uses acronym casing** (e.g. RDS `set_rds_db_fault_policy`)
  no longer fail with `AttributeError`.
- **The containerized `kubectl` fallback uses `alpine/kubectl:1.35.4`**, because
  `bitnami/kubectl:1.31.0` was removed from Docker Hub. Helm moves to `alpine/helm:3.22.1`.

## Upgrading to 0.3.0

Behavior changes since 0.2.3:

- **`call_operation` responses are slimmer.** The result keeps `service`, `operation`, `region`
  and `response`; the remaining metadata is dropped, null/empty values are removed and lists
  longer than `max_items` (default 20) are cut with a `_truncated` hint. Pass `verbose=true`
  for the full result or `max_items=0` to disable the list cap.
- **SSH host keys are pinned on first use.** `ssh_*` tools trust a new host once and store
  its key in `~/.mcp-hwc/known_hosts` (override with `MCP_HWC_KNOWN_HOSTS`). A changed key is
  rejected. Pass `allow_unknown_host=false` to refuse hosts you have not already trusted.
  If a server is recreated or its IP is reused, its key changes and the connection fails with
  a host key mismatch; after confirming the change is expected, run
  `ssh-keygen -R <host> -f ~/.mcp-hwc/known_hosts` (or `~/.ssh/known_hosts`, whichever holds the
  old key) and retry.
- **`ecs_create_vm` no longer returns the generated password** unless `return_password=true`. To connect via SSH: pass `admin_password` to `ecs_create_vm` and reuse it as the `password` parameter for `ssh_*` tools, or pass `return_password=true` to receive the generated password. (`private_key_path` only works for a key already baked into the image; `ecs_create_vm` cannot inject a key pair.) If the generated password was discarded, recover access with the SDK operation `reset_server_password` via `huaweicloud_call_operation` (service `ecs`).
