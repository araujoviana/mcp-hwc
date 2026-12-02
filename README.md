<img src="docs/assets/logo.png" alt="mcp-hwc logo" width="80" height="80">

# mcp-hwc

An MCP server that lets Claude Code, OpenCode or any other MCP client manage **Huawei Cloud** in plain language. It covers every service in Huawei's Python SDK (194 of them) and has dedicated tools for the jobs that need more than a single API call: creating VMs, working with OBS buckets, querying logs, Kubernetes, SSH and a few others.

Operations create real resources that cost real money. Read what the assistant plans to do before you approve a tool call.

## Quick start

You need Python 3.13+, [uv](https://docs.astral.sh/uv/), and a Huawei Cloud access key (*My Credentials → Access Keys*).

```bash
git clone https://github.com/araujoviana/mcp-hwc && cd mcp-hwc
uv sync --dev

cp .env.example .env
# put your HWC_AK and HWC_SK in .env
```

Then connect your assistant.

**Claude Code**
```bash
claude mcp add hwc -- uv --directory /path/to/mcp-hwc run mcp-hwc
```

**OpenCode** (`~/.config/opencode/opencode.jsonc` or `.opencode/opencode.json`)
```json
"mcp": {
  "hwc": {
    "type": "local",
    "command": ["uv", "--directory", "/path/to/mcp-hwc", "run", "mcp-hwc"],
    "enabled": true
  }
}
```

For other clients, `uv --directory /path/to/mcp-hwc run mcp-hwc --generate-config` prints a config snippet.

## What you can ask

- *"Create an Ubuntu VM in São Paulo that I can SSH into"*
- *"Upload this file to bucket `my-data` and get a signed URL"*
- *"Query LTS logs for error traces in the last hour"*
- *"Get the kubeconfig for my CCE cluster and list the failing pods"*
- *"Push local image `my-app:v1` to SWR"*
- *"Deploy this directory as a FunctionGraph function"*
- *"Run `SHOW DATABASES` in Hive on MRS cluster `analytics`"*
- *"Estimate the monthly cost of a c6.large.2 ECS with 100 GB SSD in Santiago"*

You never need to set a region or project ID up front. The region comes from your request (aliases like `santiago` or `sao paulo` work) and the project ID is resolved through IAM.

## Configuration

Set variables in `.env` (or the file named by `MCP_HWC_ENV_FILE`) or export them in your shell.

| Variable | Description |
| :--- | :--- |
| `HWC_AK`, `HWC_SK` | **Required.** Access key pair. |
| `HWC_SECURITY_TOKEN` | Temporary token, if you use STS credentials. |
| `MCP_HWC_TOOLSETS` | Which toolsets to expose. Everything is on by default; see [Tools](#tools). |
| `MCP_HWC_READ_ONLY` | Set to `1`, `true` or `t` to expose read-only tools only. See [Safety](#safety). |

<details>
<summary>Advanced variables</summary>

| Variable | Description |
| :--- | :--- |
| `HWC_REGION` | Default region, such as `sa-brazil-1`. Inferred when omitted. |
| `HWC_PROJECT_ID` | Project ID. Resolved through IAM when omitted. |
| `MCP_HWC_MAX_OUTPUT_CHARS` | Default output budget in characters (20000). See [Output size](#output-size). |
| `MCP_HWC_ENV_FILE` | Path to a custom `.env` file. |
| `MCP_HWC_CLI_BACKEND` | How CLI-based tools run: `auto`, `local` or `container`. |
| `MCP_HWC_KUBECTL_IMAGE` | Image used when `kubectl` runs in a container. |
| `MCP_HWC_KNOWN_HOSTS` | `known_hosts` file used to verify SSH host keys. |
| `MCP_HWC_SPOOL_BUCKET`, `MCP_HWC_SPOOL_REGION` | OBS bucket (and its region) that holds large query results. |

</details>

Two command-line flags mirror the toolset and read-only variables and take priority over them: `--toolsets <list>` and `--read-only`.

### Several accounts

Put one profile file next to `.env` for each account (`.env.work`, `.env.personal`). Then ask *"Switch to my work account"* or *"Which account is active?"*, and the assistant calls `account_switch_profile` or `account_list_profiles`.

## Tools

Tools are grouped into toolsets, and **all of them are enabled by default (39 tools)**. Dedicated tools exist where a task needs several steps or a different SDK. Everything else goes through the generic `api_*` tools, which reach any of the 194 services: `api_list_services` and `api_list_operations` to explore, `api_describe_operation` to see the parameters, then `api_read` or `api_write` to call it.

| Toolset | Tools |
| :--- | :--- |
| `account` | `account_list_profiles`, `account_switch_profile` |
| `api` | `api_list_services`, `api_list_operations`, `api_describe_operation`, `api_read`, `api_write`, `api_wait_condition` |
| `compute` | `ecs_list_flavors`, `ecs_create_vm` |
| `storage` | `obs_list_buckets`, `obs_create_bucket`, `obs_list_objects`, `obs_get_object`, `obs_put_object`, `obs_download_object`, `obs_delete_resource` |
| `observability` | `lts_query_logs` |
| `kubernetes` | `cce_create_kubeconfig`, `cce_wait_resource`, `k8s_get_resource`, `k8s_apply_manifest`, `k8s_get_logs`, `k8s_exec_pod` |
| `containers` | `swr_push_image` |
| `serverless` | `functiongraph_deploy_function` |
| `bigdata` | `mrs_list_clusters`, `mrs_run_sql`, `mrs_submit_job`, `mrs_exec_node`, `mrs_run_component` |
| `pricing` | `pricing_discover_specs`, `pricing_create_quote`, `pricing_list_quotes`, `pricing_get_quote` |
| `sfs` | `sfs_create_share` |
| `ssh` | `ssh_exec_command`, `ssh_upload_file`, `ssh_download_file` |

Every tool schema takes up space in the model's context. If you want a smaller catalog, narrow it:

```bash
MCP_HWC_TOOLSETS=default                    # the first five toolsets (18 tools)
MCP_HWC_TOOLSETS=default,kubernetes,ssh     # those five plus two more
MCP_HWC_TOOLSETS=compute,storage            # only what you list
```

Default values for common services, such as safe settings for a new VM, are published as MCP resources: `hwc://defaults` lists the services and `hwc://defaults/{service}` returns the recommended settings for one.

## Output size

Large results are cut so one call cannot fill the model's context. The budget is **20,000 characters** (about 5k tokens). Change it for everything with `MCP_HWC_MAX_OUTPUT_CHARS`, or for one call with the `max_output_chars` argument. The ceiling is 1,000,000.

- **Text output** (`ssh_exec_command`, `k8s_get_logs`, `k8s_exec_pod`, `k8s_get_resource`): the middle is cut and the start and end are kept, since errors usually sit at the end. The text says how many characters were left out.
- **Structured results** (`api_read`, `api_write`, `api_wait_condition`, `kubectl ... -o json`): lists are shortened to as many items as fit. The response then carries a `truncated` field with the real totals, so the assistant knows more exists.
- **`fields`** on `api_read` and `api_write` keeps only the keys you name, for example `["id", "name"]` or a dotted path such as `"security_groups.name"`. It is the best way to read a long list in full, and when it is set `api_read` no longer caps the number of items. A name that matches nothing is an error that lists the keys that do exist.

## Safety

- **Read-only mode.** `MCP_HWC_READ_ONLY=1` (or `--read-only`) hides every tool that can change something and stops large results from being written to OBS.
- **`api_read` refuses what it cannot prove is a read.** It runs verified `GET`/`HEAD` operations and a short, audited list of `POST` operations. Anything else is sent back to `api_write`, so a mutating call can't slip through the read path.
- **Safe defaults.** `ecs_create_vm` creates private VMs and never opens SSH to `0.0.0.0/0` unless you give an `ssh_cidr`. `sfs_create_share` does not return the share password, and `ssh_*` tools reject unknown hosts when `allow_unknown_host` is false.
- **Secrets stay out of output.** Passwords and tokens are masked in CLI output, and the container backend logs out of Docker when it finishes.

## Upgrading

**0.7.0**: `api_wait_condition` no longer returns `last_result` (the whole response, which duplicated `value`). Responses that were shortened now report it in a `truncated` field; before, the notice was lost on the way out. `api_list_services` matches names and aliases only, and returns a short list unless you pass a `query`.

### From 0.4.x

0.5.0 renamed and removed tools. `MCP_HWC_ENABLE_SERVICE_TOOLS`, `postgres_execute_sql` and `helm_action` are gone, and so are the per-service `*_list_operations`, `*_describe_operation` and `*_call_operation` tools. Use the `api_*` tools instead.

<details>
<summary>Old tool names and their replacements</summary>

| 0.4.x | Now |
| :--- | :--- |
| `hwc_list_profiles`, `hwc_switch_profile` | `account_list_profiles`, `account_switch_profile` |
| `huaweicloud_list_services` | `api_list_services` |
| `huaweicloud_list_operations`, `huaweicloud_summarize_capabilities` | `api_list_operations` |
| `huaweicloud_describe_operation` | `api_describe_operation` |
| `huaweicloud_call_operation` | `api_read` or `api_write` |
| `huaweicloud_wait_for_condition` | `api_wait_condition` |
| `huaweicloud_resolve_defaults` | resource `hwc://defaults/{service}` |
| `ecs_list_compatible_flavors` | `ecs_list_flavors` |
| `obs_manage_bucket` | `obs_list_buckets`, `obs_create_bucket`, `obs_delete_resource` |
| `obs_manage_object` | `obs_list_objects`, `obs_get_object`, `obs_put_object`, `obs_delete_resource` |
| `obs_transfer` | `obs_put_object` (with `source_path`), `obs_download_object` |
| `cce_get_kubeconfig`, `cce_wait_for_resource` | `cce_create_kubeconfig`, `cce_wait_resource` |
| `k8s_resource` | `k8s_get_resource`, `k8s_apply_manifest` |
| `k8s_exec_logs` | `k8s_get_logs`, `k8s_exec_pod` |
| `swr_upload_image` | `swr_push_image` |
| `functiongraph_deploy_code` | `functiongraph_deploy_function` |
| `mrs_node_execute`, `mrs_component_cli` | `mrs_exec_node`, `mrs_run_component` |
| `price_catalog`, `price_quote` | `pricing_discover_specs`, `pricing_create_quote`, `pricing_list_quotes`, `pricing_get_quote` |
| `sfs_create_accessible_share` | `sfs_create_share` |
| `ssh_execute` | `ssh_exec_command` |
| `postgres_execute_sql` | removed |
| `helm_action` | removed; use the `k8s_*` tools or the local `helm` CLI |

</details>

## Development

```bash
uv run pytest          # tests
uv run ruff check .    # lint
```
