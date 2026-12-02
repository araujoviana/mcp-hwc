from __future__ import annotations

from typing import Annotated, Literal

from mcp.types import ToolAnnotations
from pydantic import Field

from mcp_hwc.cloud_services.cli_service import ContainerMount
from mcp_hwc.core import service_factory
from mcp_hwc.core.output_limits import MaxOutputChars, truncate_text
from mcp_hwc.core.response_compaction import compact_to_budget
from mcp_hwc.core.tool_registry import ToolRegistry
from mcp_hwc.schemas.outputs import (
    K8sExecOutput,
    K8sLogsOutput,
    K8sResourceOutput,
    KubeconfigOutput,
    WaitConditionOutput,
)
from mcp_hwc.utils.local_artifacts import (
    parse_json_output,
    prepare_kubeconfig_for_backend,
    resolve_existing_path,
    resolve_output_path,
    serialize_kubeconfig_document,
)
from mcp_hwc.utils.polling import extract_path_value, wait_for_service_value

_RO_CLOUD = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True
)
_WRITE_CLOUD = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True
)
_DESTRUCTIVE_IDEMPOTENT_CLOUD = ToolAnnotations(
    readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=True
)
_DESTRUCTIVE_CLOUD = ToolAnnotations(
    readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=True
)


def cce_create_kubeconfig(
    cluster_id: Annotated[str, Field(description="CCE cluster UUID.")],
    region: Annotated[str, Field(description="Region code or alias (e.g. sa-brazil-1).")],
    duration_days: Annotated[
        int,
        Field(description="Client certificate validity in days.", ge=1),
    ] = 7,
    destination_path: Annotated[
        str | None,
        Field(description="Optional local output path for kubeconfig JSON."),
    ] = None,
) -> KubeconfigOutput:
    """Issue a CCE cluster client certificate and save a local kubeconfig (0600)."""

    def export_kubeconfig() -> dict[str, object]:
        if duration_days <= 0:
            raise ValueError("duration_days must be greater than zero")

        service = service_factory.get_resolved_sdk_service("cce", region=region)
        result = service.call_operation(
            "create_kubernetes_cluster_cert",
            {
                "cluster_id": cluster_id,
                "body": {"duration": duration_days},
            },
        )

        output_path = resolve_output_path(
            destination_path,
            prefix=f"{cluster_id[:8]}-",
            suffix=".kubeconfig.json",
        )
        kubeconfig_text = serialize_kubeconfig_document(result["response"])
        output_path.write_text(kubeconfig_text, encoding="utf-8")
        try:
            output_path.chmod(0o600)
        except OSError:
            pass

        return {
            "cluster_id": cluster_id,
            "region": region,
            "kubeconfig_path": str(output_path),
            "current_context": result["response"].get("current-context")
            or result["response"].get("current_context"),
            "expires_in_days": duration_days,
            "written": True,
        }

    return KubeconfigOutput.model_validate(service_factory._run_tool_call(export_kubeconfig))


def cce_wait_resource(
    region: Annotated[str, Field(description="Region code or alias.")],
    resource_type: Annotated[
        Literal["cluster", "node_pool", "node"],
        Field(description="CCE resource type to monitor."),
    ],
    resource_id: Annotated[str, Field(description="CCE resource UUID.")],
    cluster_id: Annotated[
        str | None,
        Field(description="Parent CCE cluster UUID (required for node_pool and node)."),
    ] = None,
    timeout_seconds: Annotated[
        int,
        Field(description="Max wait time in seconds.", ge=1, le=3600),
    ] = 1800,
) -> WaitConditionOutput:
    """Poll CCE cluster, node pool, or node provisioning status until ready."""

    def run() -> dict[str, object]:
        op = {
            "cluster": "show_cluster",
            "node_pool": "show_node_pool",
            "node": "show_node",
        }[resource_type]
        expected = {
            "cluster": "Available",
            "node_pool": ("", "Active", "Synchronized"),
            "node": "Active",
        }[resource_type]
        mode = {
            "cluster": "equals",
            "node_pool": "one_of",
            "node": "equals",
        }[resource_type]
        res = wait_for_service_value(
            service_factory.get_sdk_service("cce", region=region),
            operation=op,
            parameters={
                "cluster": {"cluster_id": resource_id},
                "node_pool": {"cluster_id": cluster_id, "node_pool_id": resource_id},
                "node": {"cluster_id": cluster_id, "node_id": resource_id},
            }[resource_type],
            response_path="response.status.phase",
            expected_value=expected,
            match_mode=mode,
            timeout_seconds=timeout_seconds,
        )
        return {
            "service": "cce",
            "operation": op,
            "region": region,
            "response_path": "response.status.phase",
            "match_mode": mode,
            "expected_value": expected,
            "matched": True,
            "value": extract_path_value(res, "response.status.phase", missing_ok=True),
            "last_result": res,
        }

    return WaitConditionOutput.model_validate(service_factory._run_tool_call(run))


def k8s_get_resource(
    kubeconfig_path: Annotated[str, Field(description="Local path to cluster kubeconfig.")],
    resource: Annotated[str, Field(description="Kubernetes resource (e.g. pods, deployment/app).")],
    namespace: Annotated[str | None, Field(description="Target namespace.")] = None,
    all_namespaces: Annotated[bool, Field(description="Query across all namespaces.")] = False,
    selector: Annotated[str | None, Field(description="Label selector (-l).")] = None,
    for_condition: Annotated[
        str | None,
        Field(description="Optional kubectl wait condition (e.g. condition=Available)."),
    ] = None,
    timeout_seconds: Annotated[
        int,
        Field(description="Timeout for wait mode in seconds.", ge=1, le=3600),
    ] = 300,
    output: Annotated[str, Field(description="kubectl output format (e.g. json, wide).")] = "",
    max_output_chars: MaxOutputChars = None,
) -> K8sResourceOutput:
    """Inspect or wait on Kubernetes resources via kubectl get/wait."""

    def run() -> dict[str, object]:
        if not resource.strip():
            raise ValueError("resource is required")
        execution_backend = service_factory.get_cli_backend_from_env()
        resolved_image = service_factory.get_cli_image_from_env("kubectl")
        backend = service_factory.get_cli_service().resolve_backend(
            "kubectl",
            backend=execution_backend,
            container_image=resolved_image,
        )
        kubeconfig_args, mounts = prepare_kubeconfig_for_backend(
            kubeconfig_path,
            context=None,
            backend=backend,
        )

        if for_condition:
            args = [
                *kubeconfig_args,
                "wait",
                resource,
                "--for",
                for_condition,
                "--timeout",
                f"{timeout_seconds}s",
            ]
            if namespace:
                args.extend(["-n", namespace])
            result = service_factory.execute_cli_tool(
                "kubectl",
                args,
                execution_backend=backend,
                container_image=resolved_image,
                mounts=mounts,
            )
            return {
                **result,
                "resource_type": "kubernetes",
                "resource": resource,
                "namespace": namespace,
                "wait_satisfied": True,
            }

        args = [*kubeconfig_args, "get", resource]
        if output:
            args.extend(["-o", output])
        if all_namespaces:
            args.append("--all-namespaces")
        elif namespace:
            args.extend(["-n", namespace])
        if selector:
            args.extend(["-l", selector])

        result = service_factory.execute_cli_tool(
            "kubectl",
            args,
            execution_backend=backend,
            container_image=resolved_image,
            mounts=mounts,
        )
        parsed = parse_json_output(result["stdout"]) if output == "json" else None
        response_data = {
            **result,
            "resource_type": "kubernetes",
            "resource": resource,
            "namespace": namespace,
        }
        if output == "json" and parsed is not None:
            # Empty values are kept: `emptyDir: {}` and similar are real manifest settings.
            shown, truncations = compact_to_budget(
                parsed, max_items=0, max_chars=max_output_chars, strip_empty=False
            )
            response_data["parsed_output"] = shown
            response_data.pop("stdout", None)
            if truncations:
                response_data["truncated"] = {"lists": truncations}
        else:
            response_data["parsed_output"] = None
            response_data["stdout"] = truncate_text(result.get("stdout"), max_output_chars)
        return response_data

    return K8sResourceOutput.model_validate(service_factory._run_tool_call(run))


def k8s_apply_manifest(
    kubeconfig_path: Annotated[str, Field(description="Local path to cluster kubeconfig.")],
    manifest: Annotated[
        str | None,
        Field(description="Inline YAML/JSON manifest (mutually exclusive with manifest_path)."),
    ] = None,
    manifest_path: Annotated[
        str | None,
        Field(description="Local manifest file path (mutually exclusive with manifest)."),
    ] = None,
    namespace: Annotated[str | None, Field(description="Target namespace.")] = None,
    server_side: Annotated[bool, Field(description="Use server-side apply.")] = False,
    validate: Annotated[bool, Field(description="Enable schema validation before apply.")] = True,
) -> K8sResourceOutput:
    """Apply a Kubernetes YAML/JSON manifest via kubectl apply."""

    def run() -> dict[str, object]:
        if bool(manifest) == bool(manifest_path):
            raise ValueError("Provide exactly one of manifest or manifest_path")

        execution_backend = service_factory.get_cli_backend_from_env()
        resolved_image = service_factory.get_cli_image_from_env("kubectl")
        backend = service_factory.get_cli_service().resolve_backend(
            "kubectl",
            backend=execution_backend,
            container_image=resolved_image,
        )
        kubeconfig_args, mounts = prepare_kubeconfig_for_backend(
            kubeconfig_path,
            context=None,
            backend=backend,
        )

        args_list = [*kubeconfig_args, "apply", "-f"]
        input_text = manifest
        if manifest_path:
            resolved_manifest_path = resolve_existing_path(manifest_path)
            if backend == "container":
                mounted_manifest_path = "/tmp/mcp-hwc-manifest.yaml"
                mounts.append(
                    ContainerMount(resolved_manifest_path, mounted_manifest_path, read_only=True)
                )
                args_list.append(mounted_manifest_path)
            else:
                args_list.append(str(resolved_manifest_path))
            input_text = None
        else:
            args_list.append("-")

        if namespace:
            args_list.extend(["-n", namespace])
        if not validate:
            args_list.append("--validate=false")
        if server_side:
            args_list.append("--server-side")

        result = service_factory.execute_cli_tool(
            "kubectl",
            args_list,
            execution_backend=backend,
            container_image=resolved_image,
            input_text=input_text,
            mounts=mounts,
        )
        return {
            **result,
            "resource_type": "kubernetes",
            "namespace": namespace,
            "applied": True,
        }

    return K8sResourceOutput.model_validate(service_factory._run_tool_call(run))


def k8s_get_logs(
    kubeconfig_path: Annotated[str, Field(description="Local path to cluster kubeconfig.")],
    pod: Annotated[str, Field(description="Pod name.")],
    namespace: Annotated[str | None, Field(description="Pod namespace.")] = None,
    container: Annotated[str | None, Field(description="Container name (multi-container pods).")] = None,
    tail_lines: Annotated[int, Field(description="Number of trailing lines.", ge=1)] = 200,
    since: Annotated[str | None, Field(description="Relative duration (e.g. 10m, 1h).")] = None,
    previous: Annotated[bool, Field(description="Fetch previous terminated container logs.")] = False,
    max_output_chars: MaxOutputChars = None,
) -> K8sLogsOutput:
    """Fetch container logs from a Kubernetes pod via kubectl logs."""

    def run() -> dict[str, object]:
        if not pod.strip():
            raise ValueError("pod is required")
        if tail_lines <= 0:
            raise ValueError("tail_lines must be greater than zero")

        execution_backend = service_factory.get_cli_backend_from_env()
        resolved_image = service_factory.get_cli_image_from_env("kubectl")
        backend = service_factory.get_cli_service().resolve_backend(
            "kubectl",
            backend=execution_backend,
            container_image=resolved_image,
        )
        kubeconfig_args, mounts = prepare_kubeconfig_for_backend(
            kubeconfig_path,
            context=None,
            backend=backend,
        )

        args = [*kubeconfig_args, "logs", pod, "--tail", str(tail_lines)]
        if namespace:
            args.extend(["-n", namespace])
        if container:
            args.extend(["-c", container])
        if since:
            args.extend(["--since", since])
        if previous:
            args.append("--previous")

        result = service_factory.execute_cli_tool(
            "kubectl",
            args,
            execution_backend=backend,
            container_image=resolved_image,
            mounts=mounts,
        )
        return {
            **result,
            "resource": pod,
            "namespace": namespace,
            "container": container,
            "logs": truncate_text(result["stdout"], max_output_chars),
        }

    return K8sLogsOutput.model_validate(service_factory._run_tool_call(run))


def k8s_exec_pod(
    kubeconfig_path: Annotated[str, Field(description="Local path to cluster kubeconfig.")],
    pod: Annotated[str, Field(description="Target pod name.")],
    namespace: Annotated[str, Field(description="Pod namespace.")],
    command: Annotated[str, Field(description="Shell command to execute inside the pod.")],
    container: Annotated[str | None, Field(description="Container name (multi-container pods).")] = None,
    max_output_chars: MaxOutputChars = None,
) -> K8sExecOutput:
    """Execute a shell command inside a Kubernetes pod via kubectl exec."""

    def run() -> dict[str, object]:
        if not pod.strip():
            raise ValueError("pod is required")
        if not namespace.strip():
            raise ValueError("namespace is required")
        if not command.strip():
            raise ValueError("command is required")

        execution_backend = service_factory.get_cli_backend_from_env()
        resolved_image = service_factory.get_cli_image_from_env("kubectl")
        backend = service_factory.get_cli_service().resolve_backend(
            "kubectl",
            backend=execution_backend,
            container_image=resolved_image,
        )
        kubeconfig_args, mounts = prepare_kubeconfig_for_backend(
            kubeconfig_path,
            context=None,
            backend=backend,
        )

        args = [*kubeconfig_args, "exec", pod, "-n", namespace]
        if container:
            args.extend(["-c", container])
        args.extend(["--", "sh", "-lc", command])

        result = service_factory.execute_cli_tool(
            "kubectl",
            args,
            execution_backend=backend,
            container_image=resolved_image,
            mounts=mounts,
        )
        return {
            **result,
            "stdout": truncate_text(result.get("stdout"), max_output_chars),
            "stderr": truncate_text(result.get("stderr"), max_output_chars),
            "pod": pod,
            "namespace": namespace,
            "container": container,
        }

    return K8sExecOutput.model_validate(service_factory._run_tool_call(run))


def register_k8s_tools(registry: ToolRegistry) -> None:
    registry.tool(
        "kubernetes",
        name="cce_create_kubeconfig",
        title="Create CCE Kubeconfig",
        annotations=_WRITE_CLOUD,
    )(cce_create_kubeconfig)
    registry.tool(
        "kubernetes",
        name="cce_wait_resource",
        title="Wait for CCE Resource",
        annotations=_RO_CLOUD,
    )(cce_wait_resource)
    registry.tool(
        "kubernetes",
        name="k8s_get_resource",
        title="Get Kubernetes Resource",
        annotations=_RO_CLOUD,
    )(k8s_get_resource)
    registry.tool(
        "kubernetes",
        name="k8s_apply_manifest",
        title="Apply Kubernetes Manifest",
        annotations=_DESTRUCTIVE_IDEMPOTENT_CLOUD,
    )(k8s_apply_manifest)
    registry.tool(
        "kubernetes",
        name="k8s_get_logs",
        title="Get Pod Logs",
        annotations=_RO_CLOUD,
    )(k8s_get_logs)
    registry.tool(
        "kubernetes",
        name="k8s_exec_pod",
        title="Exec in Kubernetes Pod",
        annotations=_DESTRUCTIVE_CLOUD,
    )(k8s_exec_pod)
