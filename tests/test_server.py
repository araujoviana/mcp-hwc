import base64
import io
import json
import shutil
import subprocess
import zipfile
from types import SimpleNamespace

import pytest
from mcp.server.fastmcp.exceptions import ToolError


@pytest.fixture(autouse=True)
def setup_env(monkeypatch):
    monkeypatch.setenv("HWC_AK", "fake-ak")
    monkeypatch.setenv("HWC_SK", "fake-sk")


from mcp.shared.memory import create_connected_server_and_client_session

from mcp_hwc import server
from mcp_hwc.cloud_services.obs_service import ObsServiceError
from mcp_hwc.core import service_factory
from mcp_hwc.routers import (
    api as api_router,
)
from mcp_hwc.routers import (
    compute as compute_router,
)
from mcp_hwc.routers import (
    containers as containers_router,
)
from mcp_hwc.routers import (
    k8s as k8s_router,
)
from mcp_hwc.routers import (
    obs as obs_router,
)
from mcp_hwc.routers import (
    observability as observability_router,
)
from mcp_hwc.routers import (
    serverless as serverless_router,
)
from mcp_hwc.routers import (
    sfs as sfs_router,
)
from mcp_hwc.routers import (
    ssh as ssh_router,
)
from mcp_hwc.utils import polling as polling_utils


class FakeObsService:
    def list_buckets(self) -> dict[str, object]:
        return {
            "endpoint": "https://obs.myhuaweicloud.com",
            "bucket_count": 1,
            "buckets": [
                {
                    "name": "alpha",
                    "location": "ap-southeast-1",
                    "endpoint": "https://obs.ap-southeast-1.myhuaweicloud.com",
                    "created_at": None,
                }
            ],
        }

    def create_bucket(
        self,
        bucket_name: str,
        region: str | None = None,
    ) -> dict[str, object]:
        return {
            "bucket": bucket_name,
            "location": region or "ap-southeast-1",
            "endpoint": "https://obs.ap-southeast-1.myhuaweicloud.com",
            "created": True,
        }

    def list_objects(
        self,
        bucket_name: str,
        prefix: str | None = None,
        max_keys: int = 100,
        marker: str | None = None,
        region: str | None = None,
    ) -> dict[str, object]:
        return {
            "bucket": bucket_name,
            "region": region or "ap-southeast-1",
            "endpoint": "https://obs.ap-southeast-1.myhuaweicloud.com",
            "prefix": prefix,
            "max_keys": max_keys,
            "marker": marker,
            "objects": [{"key": "notes.txt", "size": 4}],
            "common_prefixes": [],
            "is_truncated": False,
            "next_marker": None,
            "location": "ap-southeast-1",
        }

    def get_bucket_location(self, bucket_name: str) -> dict[str, str]:
        return {
            "bucket": bucket_name,
            "location": "ap-southeast-1",
            "endpoint": "https://obs.ap-southeast-1.myhuaweicloud.com",
        }

    def head_bucket(
        self,
        bucket_name: str,
        region: str | None = None,
    ) -> dict[str, object]:
        return {
            "bucket": bucket_name,
            "region": region or "ap-southeast-1",
            "endpoint": "https://obs.ap-southeast-1.myhuaweicloud.com",
            "status": 200,
            "request_id": "req-1",
        }

    def get_object_text(
        self,
        bucket_name: str,
        object_key: str,
        encoding: str = "utf-8",
        region: str | None = None,
    ) -> dict[str, object]:
        return {
            "bucket": bucket_name,
            "key": object_key,
            "region": region or "ap-southeast-1",
            "endpoint": "https://obs.ap-southeast-1.myhuaweicloud.com",
            "encoding": encoding,
            "size_bytes": 4,
            "text": "demo",
        }

    def head_object(
        self,
        bucket_name: str,
        object_key: str,
        version_id: str | None = None,
        region: str | None = None,
    ) -> dict[str, object]:
        return {
            "bucket": bucket_name,
            "key": object_key,
            "region": region or "ap-southeast-1",
            "endpoint": "https://obs.ap-southeast-1.myhuaweicloud.com",
            "etag": "etag-1",
            "content_length": 4,
            "content_type": "text/plain",
            "last_modified": "2026-01-01T00:00:00.000Z",
            "version_id": version_id,
            "metadata": {},
        }

    def put_text_object(
        self,
        bucket_name: str,
        object_key: str,
        content: str,
        region: str | None = None,
    ) -> dict[str, object]:
        return {
            "bucket": bucket_name,
            "key": object_key,
            "region": region or "ap-southeast-1",
            "endpoint": "https://obs.ap-southeast-1.myhuaweicloud.com",
            "etag": "etag-1",
            "version_id": None,
            "object_url": f"https://example/{bucket_name}/{object_key}",
        }

    def upload_file(
        self,
        bucket_name: str,
        source_path: str,
        object_key: str | None = None,
        region: str | None = None,
    ) -> dict[str, object]:
        return {
            "bucket": bucket_name,
            "key": object_key or "payload.bin",
            "region": region or "ap-southeast-1",
            "endpoint": "https://obs.ap-southeast-1.myhuaweicloud.com",
            "source_path": source_path,
            "size_bytes": 4,
            "etag": "etag-upload",
            "version_id": None,
            "object_url": f"https://example/{bucket_name}/{object_key or 'payload.bin'}",
        }

    def download_object(
        self,
        bucket_name: str,
        object_key: str,
        destination_path: str,
        region: str | None = None,
    ) -> dict[str, object]:
        return {
            "bucket": bucket_name,
            "key": object_key,
            "region": region or "ap-southeast-1",
            "endpoint": "https://obs.ap-southeast-1.myhuaweicloud.com",
            "destination_path": destination_path,
            "size_bytes": 4,
            "etag": None,
            "downloaded": True,
        }

    def delete_object(
        self,
        bucket_name: str,
        object_key: str,
        version_id: str | None = None,
        region: str | None = None,
    ) -> dict[str, object]:
        return {
            "bucket": bucket_name,
            "key": object_key,
            "region": region or "ap-southeast-1",
            "endpoint": "https://obs.ap-southeast-1.myhuaweicloud.com",
            "version_id": version_id,
            "deleted": True,
        }

    def delete_bucket(
        self,
        bucket_name: str,
        region: str | None = None,
    ) -> dict[str, object]:
        return {
            "bucket": bucket_name,
            "region": region or "ap-southeast-1",
            "endpoint": "https://obs.ap-southeast-1.myhuaweicloud.com",
            "deleted": True,
        }


class FakeSdkService:
    def __init__(self, service_name: str):
        self._service_name = service_name

    def list_operations(
        self,
        query: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict[str, object]:
        return {
            "service": self._service_name,
            "region": "ap-southeast-1",
            "endpoint": f"https://{self._service_name}.ap-southeast-1.myhuaweicloud.com",
            "total_count": 1,
            "returned_count": 1,
            "offset": offset,
            "limit": limit,
            "operations": [f"{self._service_name}_demo_operation"],
        }

    def describe_operation(
        self,
        operation: str,
        max_depth: int = 4,
        dense_only: bool = True,
    ) -> dict[str, object]:
        result = {
            "service": self._service_name,
            "operation": operation,
            "request_model": "DemoRequest",
            "dense_signature": "interface DemoRequest {}",
            "notes": "demo",
        }
        if not dense_only:
            result["request_schema"] = {"kind": "object", "model": "DemoRequest", "fields": []}
            result["request_template"] = {}
        return result

    def call_operation(
        self,
        operation: str,
        parameters: dict[str, object] | None = None,
        fields: list[str] | None = None,
    ) -> dict[str, object]:
        return {
            "service": self._service_name,
            "operation": operation,
            "region": "ap-southeast-1",
            "endpoint": f"https://{self._service_name}.ap-southeast-1.myhuaweicloud.com",
            "response": {"ok": True, "parameters": parameters or {}},
        }


class FakeSshService:
    def execute(self, **kwargs) -> dict[str, object]:
        return {
            "host": kwargs["host"],
            "port": kwargs["port"],
            "username": kwargs["username"],
            "command": kwargs["command"],
            "exit_status": 0,
            "stdout": "ok",
            "stderr": "",
        }

    def upload_file(self, **kwargs) -> dict[str, object]:
        return {
            "host": kwargs["host"],
            "port": kwargs["port"],
            "username": kwargs["username"],
            "local_path": kwargs["local_path"],
            "remote_path": kwargs["remote_path"],
            "size_bytes": 4,
            "uploaded": True,
        }

    def download_file(self, **kwargs) -> dict[str, object]:
        return {
            "host": kwargs["host"],
            "port": kwargs["port"],
            "username": kwargs["username"],
            "remote_path": kwargs["remote_path"],
            "local_path": kwargs["local_path"],
            "size_bytes": 4,
            "downloaded": True,
        }


class FakeCliService:
    def __init__(self, backend: str = "local", stdout: str = "ok\n"):
        self.backend = backend
        self.stdout = stdout
        self.calls: list[tuple[str, object]] = []

    def resolve_backend(self, tool_name: str, *, backend: str = "auto", container_image=None):
        self.calls.append(
            (
                "resolve_backend",
                {"tool_name": tool_name, "backend": backend, "container_image": container_image},
            )
        )
        return self.backend if backend == "auto" else backend

    def execute_local(self, tool_name: str, args, **kwargs) -> dict[str, object]:
        self.calls.append(("execute_local", {"tool_name": tool_name, "args": list(args), **kwargs}))
        return {
            "backend": "local",
            "command": [tool_name, *args],
            "exit_status": 0,
            "stdout": self.stdout,
            "stderr": "",
        }

    def execute_container(
        self, *, image: str, entrypoint: str, args, mounts=None, **kwargs
    ) -> dict[str, object]:
        self.calls.append(
            (
                "execute_container",
                {
                    "image": image,
                    "entrypoint": entrypoint,
                    "args": list(args),
                    "mounts": mounts or [],
                    **kwargs,
                },
            )
        )
        return {
            "backend": "container",
            "command": [entrypoint, *args],
            "exit_status": 0,
            "stdout": self.stdout,
            "stderr": "",
        }


def test_obs_list_objects_calls_service(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_factory, "get_obs_service", lambda: FakeObsService())

    result = obs_router.obs_list_objects("demo-bucket", prefix="docs/", max_keys=10)

    assert result.bucket == "demo-bucket"
    assert result.objects[0]["key"] == "notes.txt"


def test_obs_get_object_reads_text_and_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_factory, "get_obs_service", lambda: FakeObsService())

    text_out = obs_router.obs_get_object("demo-bucket", "notes.txt", include_content=True)
    assert text_out.content == "demo"
    assert text_out.content_length == 4

    meta_out = obs_router.obs_get_object("demo-bucket", "notes.txt", include_content=False)
    assert meta_out.content is None


def test_tool_errors_are_wrapped(monkeypatch: pytest.MonkeyPatch) -> None:
    failing_service = SimpleNamespace(
        list_buckets=lambda: (_ for _ in ()).throw(ObsServiceError("boom"))
    )
    monkeypatch.setattr(service_factory, "get_obs_service", lambda: failing_service)

    with pytest.raises(ToolError, match="boom"):
        obs_router.obs_list_buckets()


def test_obs_put_object_and_delete_resource(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_factory, "get_obs_service", lambda: FakeObsService())

    with pytest.raises(ToolError, match="Provide exactly one"):
        obs_router.obs_put_object(bucket_name="demo-bucket")

    uploaded = obs_router.obs_put_object(
        bucket_name="demo-bucket",
        source_path="./payload.bin",
        object_key="payload.bin",
    )
    assert uploaded.key == "payload.bin"
    assert uploaded.size_bytes == 4

    deleted_obj = obs_router.obs_delete_resource(bucket_name="demo-bucket", object_key="payload.bin")
    assert deleted_obj.deleted is True
    assert deleted_obj.key == "payload.bin"

    deleted_bucket = obs_router.obs_delete_resource(bucket_name="demo-bucket")
    assert deleted_bucket.deleted is True
    assert deleted_bucket.key is None


def test_ecs_create_vm_uses_safe_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, str, object]] = []

    class FakeWorkflowService:
        def __init__(self, service_name: str):
            self.service_name = service_name

        def call_operation(self, operation: str, parameters=None) -> dict[str, object]:
            calls.append((self.service_name, operation, parameters))
            if self.service_name == "vpc":
                if operation == "list_vpcs":
                    return {"response": {"vpcs": [{"id": "vpc-1", "name": "vpc-default"}]}}
                if operation == "list_subnets":
                    return {"response": {"subnets": [{"id": "subnet-1", "name": "subnet-default"}]}}
                if operation == "show_subnet":
                    return {"response": {"subnet": {"id": "subnet-1", "cidr": "192.168.0.0/24"}}}
                if operation == "create_security_group":
                    return {"response": {"security_group": {"id": "sg-1"}}}
                if operation == "create_security_group_rule":
                    return {"response": {"security_group_rule": {"id": "rule-1"}}}
            if self.service_name == "ims" and operation == "list_images":
                return {
                    "response": {
                        "images": [
                            {
                                "id": "image-1",
                                "name": "Ubuntu 24.04",
                                "status": "active",
                                "__platform": "Ubuntu",
                                "__os_version": "Ubuntu 24.04 server 64bit",
                                "__os_type": "Linux",
                            }
                        ]
                    }
                }
            if self.service_name == "ecs":
                if operation == "list_flavors":
                    return {
                        "response": {
                            "flavors": [
                                {
                                    "id": "ac8.large.2",
                                    "vcpus": "2",
                                    "ram": 4096,
                                    "os_extra_specs": {"cond:operation:az": "la-south-2a(normal)"},
                                }
                            ]
                        }
                    }
                if operation == "create_servers":
                    return {
                        "service": "ecs",
                        "region": "la-south-2",
                        "response": {"job_id": "job-1", "server_ids": ["server-1"]},
                    }
            raise AssertionError((self.service_name, operation, parameters))

    monkeypatch.setattr(
        service_factory,
        "get_resolved_sdk_service",
        lambda service_name, *args, **kwargs: FakeWorkflowService(service_name),
    )

    result = compute_router.ecs_create_vm(
        region="santiago",
        name="web-01",
    )

    assert result.created is True
    assert result.waited is False
    assert result.job_id == "job-1"
    assert result.server_ids == ["server-1"]
    assert result.selected["public_access"] is False
    assert result.selected["ssh_cidr"] is None
    assert ("vpc", "create_security_group_rule") not in [
        (svc, op) for svc, op, _ in calls
    ]


def test_functiongraph_deploy_function_builds_zip_payload(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    source_file = tmp_path / "index.py"
    source_file.write_text("def handler(event, context):\n    return 'ok'\n")
    captured: dict[str, object] = {}

    class FakeFunctionGraphService:
        def call_operation(self, operation: str, parameters=None) -> dict[str, object]:
            captured["operation"] = operation
            captured["parameters"] = parameters
            return {
                "service": "functiongraph",
                "operation": operation,
                "region": "ap-southeast-1",
                "endpoint": "https://functiongraph.ap-southeast-1.myhuaweicloud.com",
                "response": {"func_urn": "urn:fss:demo", "func_name": "hello"},
            }

    monkeypatch.setattr(
        service_factory,
        "get_resolved_sdk_service",
        lambda *args, **kwargs: FakeFunctionGraphService(),
    )

    result = serverless_router.functiongraph_deploy_function(
        source_path=str(source_file),
        region="ap-southeast-1",
        func_name="hello",
        runtime="Python3.9",
        handler="index.handler",
    )

    assert captured["operation"] == "create_function"
    body = captured["parameters"]["body"]
    assert body["code_type"] == "zip"
    encoded_archive = body["func_code"]["file"]
    archive_bytes = base64.b64decode(encoded_archive)
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        assert archive.namelist() == ["index.py"]
    assert result.response["func_urn"] == "urn:fss:demo"
    assert result.archive_size_bytes > 0


def test_lts_query_logs_resolves_names_and_filters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, object]] = []

    class FakeLtsService:
        def call_operation(self, operation: str, parameters=None) -> dict[str, object]:
            calls.append((operation, parameters))
            if operation == "list_log_groups":
                return {
                    "response": {
                        "log_groups": [{"log_group_id": "group-1", "log_group_name": "app-logs"}]
                    }
                }
            if operation == "list_log_streams":
                return {
                    "response": {
                        "log_streams": [{"log_stream_id": "stream-1", "log_stream_name": "web"}]
                    }
                }
            if operation == "list_logs":
                assert parameters["log_group_id"] == "group-1"
                assert parameters["log_stream_id"] == "stream-1"
                return {
                    "service": "lts",
                    "operation": operation,
                    "region": "ap-southeast-1",
                    "endpoint": "https://lts.ap-southeast-1.myhuaweicloud.com",
                    "response": {
                        "logs": [
                            {"content": "ERROR failed request", "line_num": "1"},
                            {"content": "INFO ok", "line_num": "2"},
                        ]
                    },
                }
            raise AssertionError(operation)

    monkeypatch.setattr(
        service_factory,
        "get_resolved_sdk_service",
        lambda *args, **kwargs: FakeLtsService(),
    )

    result = observability_router.lts_query_logs(
        log_group="app-logs",
        log_stream="web",
        region="ap-southeast-1",
        keywords="ERROR",
        contains_text="failed",
    )

    assert calls[0][0] == "list_log_groups"
    assert calls[1][0] == "list_log_streams"
    assert calls[2][0] == "list_logs"
    assert result.matched_count == 1
    assert result.logs[0]["content"] == "ERROR failed request"


def test_lts_query_logs_disables_obs_spooling_in_read_only_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("MCP_HWC_SPOOL_BUCKET", "log-spool-bucket")
    monkeypatch.setenv("MCP_HWC_READ_ONLY", "1")
    obs_called = False

    class FakeLtsService:
        def call_operation(self, operation: str, parameters=None) -> dict[str, object]:
            if operation == "list_log_groups":
                return {"response": {"log_groups": [{"log_group_id": "group-1", "log_group_name": "app-logs"}]}}
            if operation == "list_log_streams":
                return {"response": {"log_streams": [{"log_stream_id": "stream-1", "log_stream_name": "web"}]}}
            if operation == "list_logs":
                return {
                    "response": {
                        "logs": [{"content": f"line {i}"} for i in range(60)],
                    },
                }
            raise AssertionError(operation)

    def fail_if_obs_called():
        nonlocal obs_called
        obs_called = True
        raise AssertionError("OBS must not be called in read-only mode")

    monkeypatch.setattr(
        service_factory,
        "get_resolved_sdk_service",
        lambda *args, **kwargs: FakeLtsService(),
    )
    monkeypatch.setattr(service_factory, "get_obs_service", fail_if_obs_called)

    result = observability_router.lts_query_logs(
        log_group="app-logs",
        log_stream="web",
        region="ap-southeast-1",
    )

    assert obs_called is False
    assert result.spooled is False
    assert len(result.logs or []) == 60


def test_swr_push_image_creates_repo_and_pushes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service_calls: list[tuple[str, object]] = []
    command_calls: list[tuple[list[str], str | None]] = []
    auth_token = base64.b64encode(b"demo:secret").decode("ascii")

    class FakeSwrService:
        def call_operation(self, operation: str, parameters=None) -> dict[str, object]:
            service_calls.append((operation, parameters))
            if operation in {"create_namespace", "create_repo"}:
                return {"response": {"ok": True}}
            if operation == "create_authorization_token":
                return {
                    "response": {
                        "auths": {"swr.ap-southeast-1.myhuaweicloud.com": {"auth": auth_token}},
                        "x_swr_expireat": "2099-01-01T00:00:00Z",
                    }
                }
            raise AssertionError(operation)

    def fake_run(command, input=None, text=None, capture_output=None, check=None, timeout=None):
        command_calls.append((command, input))
        return SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(
        service_factory,
        "get_resolved_sdk_service",
        lambda *args, **kwargs: FakeSwrService(),
    )
    monkeypatch.setattr(
        shutil, "which", lambda name: f"/usr/bin/{name}" if name == "docker" else None
    )
    monkeypatch.setattr(subprocess, "run", fake_run)

    result = containers_router.swr_push_image(
        source_image="local:dev",
        namespace="team",
        repository="app",
        region="ap-southeast-1",
    )

    assert [operation for operation, _ in service_calls] == [
        "create_namespace",
        "create_repo",
        "create_authorization_token",
    ]
    assert command_calls[0][0][:4] == ["docker", "login", "--username", "demo"]
    assert command_calls[1][0] == [
        "docker",
        "tag",
        "local:dev",
        "swr.ap-southeast-1.myhuaweicloud.com/team/app:latest",
    ]
    assert command_calls[2][0] == [
        "docker",
        "push",
        "swr.ap-southeast-1.myhuaweicloud.com/team/app:latest",
    ]
    assert result.pushed is True
    assert result.target_image == "swr.ap-southeast-1.myhuaweicloud.com/team/app:latest"


def test_cce_create_kubeconfig_writes_file(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    destination = tmp_path / "cluster.kubeconfig.json"

    class FakeCceService:
        def call_operation(self, operation: str, parameters=None) -> dict[str, object]:
            assert operation == "create_kubernetes_cluster_cert"
            assert parameters["cluster_id"] == "cluster-1"
            return {
                "api_version": "v3",
                "response": {
                    "kind": "Config",
                    "apiVersion": "v1",
                    "preferences": {},
                    "clusters": [{"name": "demo"}],
                    "users": [{"name": "demo-user"}],
                    "contexts": [{"name": "external"}],
                    "current-context": "external",
                },
            }

    monkeypatch.setattr(
        service_factory,
        "get_resolved_sdk_service",
        lambda *args, **kwargs: FakeCceService(),
    )

    result = k8s_router.cce_create_kubeconfig(
        cluster_id="cluster-1",
        region="ap-southeast-1",
        destination_path=str(destination),
    )

    assert result.written is True
    assert result.kubeconfig_path == str(destination)
    document = json.loads(destination.read_text(encoding="utf-8"))
    assert document["current-context"] == "external"


def test_k8s_apply_manifest_requires_exactly_one_source(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    kubeconfig = tmp_path / "kubeconfig"
    kubeconfig.write_text("{}", encoding="utf-8")
    fake_cli = FakeCliService(backend="local", stdout="ok\n")
    monkeypatch.setattr(service_factory, "get_cli_service", lambda: fake_cli)

    with pytest.raises(ToolError, match="Provide exactly one of manifest or manifest_path"):
        k8s_router.k8s_apply_manifest(kubeconfig_path=str(kubeconfig))

    with pytest.raises(ToolError, match="Provide exactly one of manifest or manifest_path"):
        k8s_router.k8s_apply_manifest(
            kubeconfig_path=str(kubeconfig),
            manifest="kind: Pod",
            manifest_path="/tmp/manifest.yaml",
        )

    assert fake_cli.calls == []


def test_k8s_get_resource_uses_cli_runner(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    kubeconfig = tmp_path / "kubeconfig"
    kubeconfig.write_text("{}", encoding="utf-8")
    fake_cli = FakeCliService(backend="container", stdout='{"items": []}\n')
    monkeypatch.setattr(service_factory, "get_cli_service", lambda: fake_cli)

    result = k8s_router.k8s_get_resource(
        kubeconfig_path=str(kubeconfig),
        resource="pods",
        output="json",
    )

    assert result.backend == "container"
    assert result.parsed_output == {"items": []}
    execute_call = next(call for call in fake_cli.calls if call[0] == "execute_container")
    assert "get" in execute_call[1]["args"]
    assert any(
        getattr(mount, "target", "") == "/tmp/mcp-hwc-kubeconfig"
        for mount in execute_call[1]["mounts"]
    )


def test_api_list_services_includes_taurusdb() -> None:
    result = api_router.api_list_services(query="taurus")

    assert any(service["service"] == "taurusdb" for service in result.services)


def test_api_list_operations_and_describe_include_classification() -> None:
    ops = api_router.api_list_operations(service="ecs", access_level="read", limit=10)
    assert ops.service == "ecs"
    assert ops.summary["read"] > 0
    assert all(item["access_level"] == "read" for item in ops.operations)

    desc = api_router.api_describe_operation(service="ecs", operation="list_servers_details")
    assert desc.http_method == "GET"
    assert desc.access_level == "read"
    assert desc.recommended_tool == "api_read"


def test_api_read_blocks_mutating_get_and_post_fail_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sdk_called = False

    def fail_if_called(*args, **kwargs):
        nonlocal sdk_called
        sdk_called = True
        raise AssertionError("SDK call should be blocked before execution")

    monkeypatch.setattr(
        service_factory,
        "get_resolved_sdk_service",
        lambda service_name, **kwargs: SimpleNamespace(call_operation=fail_if_called),
    )

    with pytest.raises(ToolError, match="blocked by api_read"):
        api_router.api_read(service="workspace", operation="reset_random_password")

    with pytest.raises(ToolError, match="blocked by api_read"):
        api_router.api_read(service="ecs", operation="delete_servers")

    assert sdk_called is False


def test_api_write_resolves_service_alias_and_projects_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class FakeFieldsService:
        def call_operation(self, operation, parameters=None, fields=None):
            captured["fields"] = fields
            return {"service": "taurusdb", "operation": operation, "region": "ap-southeast-1", "response": {"ok": True}}

    monkeypatch.setattr(
        service_factory,
        "get_resolved_sdk_service",
        lambda *args, **kwargs: FakeFieldsService(),
    )

    result = api_router.api_write(
        service="TaurusDB",
        operation="create_instance",
        parameters={"body": {"name": "db-01"}},
        region="ap-southeast-1",
        fields=["ok"],
    )

    assert captured["fields"] == ["ok"]
    assert result.service == "taurusdb"
    assert result.response == {"ok": True}


def test_api_wait_condition_polls_until_match_and_blocks_writes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, object]] = []
    sleep_calls: list[float] = []
    responses = iter(
        [
            {
                "service": "rds",
                "region": "la-south-2",
                "endpoint": "https://rds.la-south-2.myhuaweicloud.com",
                "response": {"instances": [{"status": "BUILD"}]},
            },
            {
                "service": "rds",
                "region": "la-south-2",
                "endpoint": "https://rds.la-south-2.myhuaweicloud.com",
                "response": {"instances": [{"status": "ACTIVE"}]},
            },
        ]
    )

    class FakePollingService:
        def call_operation(self, operation: str, parameters=None) -> dict[str, object]:
            calls.append((operation, parameters))
            return next(responses)

    monkeypatch.setattr(
        service_factory,
        "get_resolved_sdk_service",
        lambda *args, **kwargs: FakePollingService(),
    )
    monkeypatch.setattr(polling_utils.time, "sleep", sleep_calls.append)

    with pytest.raises(ToolError, match="cannot be polled"):
        api_router.api_wait_condition(
            service="ecs",
            operation="delete_servers",
            response_path="response.status",
        )

    result = api_router.api_wait_condition(
        service="rds",
        operation="list_instances",
        parameters={"id": "instance-1"},
        response_path="response.instances[0].status",
        expected_value="ACTIVE",
        region="la-south-2",
        timeout_seconds=120,
    )

    assert len(calls) == 2
    assert sleep_calls == [polling_utils.MIN_POLL_INTERVAL_SECONDS]
    assert result.matched is True
    assert result.value == "ACTIVE"


def test_sfs_create_share_hides_password_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeWorkflowService:
        def __init__(self, service_name: str):
            self.service_name = service_name

        def call_operation(self, operation: str, parameters=None) -> dict[str, object]:
            if self.service_name == "vpc":
                if operation == "list_vpcs":
                    return {"response": {"vpcs": [{"id": "vpc-1", "name": "vpc-default"}]}}
                if operation == "list_subnets":
                    return {"response": {"subnets": [{"id": "subnet-1", "name": "subnet-default"}]}}
                if operation == "show_subnet":
                    return {"response": {"subnet": {"id": "subnet-1", "cidr": "192.168.0.0/24"}}}
                if operation == "create_security_group":
                    return {"response": {"security_group": {"id": "sg-1"}}}
                if operation == "create_security_group_rule":
                    return {"response": {"security_group_rule": {"id": "rule-ssh"}}}
            if self.service_name == "sfs":
                if operation == "list_share_types":
                    return {
                        "response": {
                            "share_types": [
                                {
                                    "share_type": "standard",
                                    "available_zones": [
                                        {"available_zone": "la-south-2a", "status": "active"}
                                    ],
                                }
                            ]
                        }
                    }
                if operation == "create_share":
                    return {"response": {"id": "share-1"}}
                if operation == "show_share":
                    return {
                        "response": {
                            "id": "share-1",
                            "name": "demo-share",
                            "status": "200",
                            "export_location": "192.168.0.2:/",
                            "optional_endpoint": "192.168.0.2",
                        }
                    }
                if operation == "list_perm_rules":
                    return {"response": {"rules": [{"id": "wild-1", "ip_cidr": "*"}]}}
                if operation == "delete_perm_rule":
                    return {"response": {}}
                if operation == "create_perm_rule":
                    return {"response": {"rules": [{"id": "perm-1"}]}}
            if self.service_name == "ims" and operation == "list_images":
                return {
                    "response": {
                        "images": [
                            {
                                "id": "image-1",
                                "status": "active",
                                "__platform": "Ubuntu",
                                "__os_version": "Ubuntu 24.04 server 64bit",
                                "__os_type": "Linux",
                            }
                        ]
                    }
                }
            if self.service_name == "ecs":
                if operation == "list_flavors":
                    return {
                        "response": {
                            "flavors": [
                                {
                                    "id": "ac8.large.2",
                                    "vcpus": "2",
                                    "ram": 4096,
                                    "os_extra_specs": {"cond:operation:az": "la-south-2a(normal)"},
                                }
                            ]
                        }
                    }
                if operation == "create_servers":
                    return {"response": {"job_id": "job-1"}}
                if operation == "show_job":
                    return {"response": {"status": "SUCCESS"}}
                if operation == "list_servers_details":
                    return {
                        "response": {
                            "servers": [
                                {
                                    "id": "server-1",
                                    "name": "demo-share-client",
                                    "addresses": {
                                        "net-1": [
                                            {"addr": "192.168.0.10", "OS-EXT-IPS:type": "fixed"},
                                            {"addr": "101.44.13.13", "OS-EXT-IPS:type": "floating"},
                                        ]
                                    },
                                }
                            ]
                        }
                    }
            raise AssertionError((self.service_name, operation, parameters))

    class FakeWorkflowSshService:
        def __init__(self):
            self.commands: list[str] = []

        def execute(self, **kwargs) -> dict[str, object]:
            command = kwargs["command"]
            self.commands.append(command)
            stdout = "ok\n"
            if command.startswith("cat "):
                stdout = "sfs proof 2026-04-28T01:06:31Z\n"
            elif command.startswith("df -h "):
                stdout = "Filesystem Size\n"
            elif command.startswith("mount | grep"):
                stdout = "192.168.0.2:/ on /mnt/sfs type nfs\n"
            elif command.startswith("ls -la "):
                stdout = "proof.txt\n"
            return {"host": kwargs["host"], "port": 22, "username": "root", "command": command, "exit_status": 0, "stdout": stdout, "stderr": ""}

    fake_ssh = FakeWorkflowSshService()
    monkeypatch.setattr(
        service_factory,
        "get_resolved_sdk_service",
        lambda service_name, *args, **kwargs: FakeWorkflowService(service_name),
    )
    monkeypatch.setattr(service_factory, "get_ssh_service", lambda: fake_ssh)

    result = sfs_router.sfs_create_share(
        region="la-south-2",
        client_cidr="189.40.74.88/32",
        share_name="demo-share",
    )

    assert result.share["id"] == "share-1"
    assert result.access_vm["password_returned"] is False
    assert "password" not in result.access_vm
    assert any("mount -t nfs" in command for command in fake_ssh.commands)


def test_ssh_exec_command_defaults_allow_unknown_host_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class CapturingSshService(FakeSshService):
        def execute(self, **kwargs) -> dict[str, object]:
            captured.update(kwargs)
            return super().execute(**kwargs)

    monkeypatch.setattr(service_factory, "get_ssh_service", lambda: CapturingSshService())

    result = ssh_router.ssh_exec_command(
        host="10.0.0.10",
        username="root",
        command="uname -a",
    )

    assert result.exit_status == 0
    assert captured["allow_unknown_host"] is False


@pytest.mark.anyio
async def test_mcp_session_can_call_obs_list_buckets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_factory, "get_obs_service", lambda: FakeObsService())

    async with create_connected_server_and_client_session(
        server.mcp, raise_exceptions=True
    ) as session:
        result = await session.call_tool("obs_list_buckets", {})

    assert result.isError is False
    assert result.structuredContent["bucket_count"] == 1
    assert result.structuredContent["buckets"][0]["name"] == "alpha"


@pytest.mark.anyio
async def test_mcp_session_can_call_api_list_operations(monkeypatch: pytest.MonkeyPatch) -> None:
    async with create_connected_server_and_client_session(
        server.mcp, raise_exceptions=True
    ) as session:
        result = await session.call_tool("api_list_operations", {"service": "rds", "limit": 5})

    assert result.isError is False
    assert result.structuredContent["service"] == "rds"
    assert result.structuredContent["summary"]["read"] > 0


@pytest.mark.anyio
async def test_mcp_session_exposes_default_18_tools_and_resources() -> None:
    async with create_connected_server_and_client_session(
        server.mcp, raise_exceptions=True
    ) as session:
        tools = await session.list_tools()
        resources = await session.list_resources()
        templates = await session.list_resource_templates()

    tool_names = {tool.name for tool in tools.tools}
    assert len(tool_names) == 18
    assert "ims_list_operations" not in tool_names
    assert "postgres_execute_sql" not in tool_names
    assert "helm_action" not in tool_names
    assert "ecs_create_vm" in tool_names
    assert "api_read" in tool_names
    assert "api_write" in tool_names
    assert any(str(r.uri) == "hwc://defaults" for r in resources.resources)
    assert any(t.uriTemplate == "hwc://defaults/{service}" for t in templates.resourceTemplates)


@pytest.mark.anyio
async def test_mcp_session_read_only_mode_excludes_write_tools() -> None:
    ro_server = server.create_server(toolsets="all", read_only=True)
    async with create_connected_server_and_client_session(
        ro_server, raise_exceptions=True
    ) as session:
        tools = await session.list_tools()

    assert len(tools.tools) > 11
    for tool in tools.tools:
        assert tool.annotations is not None
        assert tool.annotations.readOnlyHint is True
    names = {t.name for t in tools.tools}
    assert "ecs_create_vm" not in names
    assert "api_write" not in names
    assert "ssh_exec_command" not in names
    assert "api_read" in names
    assert "k8s_get_logs" in names


@pytest.mark.anyio
async def test_mcp_session_can_call_ecs_create_vm(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeWorkflowService:
        def __init__(self, service_name: str):
            self.service_name = service_name

        def call_operation(self, operation: str, parameters=None) -> dict[str, object]:
            if self.service_name == "vpc":
                if operation == "list_vpcs":
                    return {"response": {"vpcs": [{"id": "vpc-1", "name": "vpc-default"}]}}
                if operation == "list_subnets":
                    return {"response": {"subnets": [{"id": "subnet-1", "name": "subnet-default"}]}}
                if operation == "show_subnet":
                    return {"response": {"subnet": {"id": "subnet-1"}}}
                if operation == "create_security_group":
                    return {"response": {"security_group": {"id": "sg-1"}}}
            if self.service_name == "ims" and operation == "list_images":
                return {
                    "response": {
                        "images": [
                            {
                                "id": "image-1",
                                "name": "Ubuntu 24.04",
                                "status": "active",
                                "__platform": "Ubuntu",
                                "__os_version": "Ubuntu 24.04 server 64bit",
                                "__os_type": "Linux",
                            }
                        ]
                    }
                }
            if self.service_name == "ecs":
                if operation == "list_flavors":
                    return {
                        "response": {
                            "flavors": [
                                {
                                    "id": "ac8.large.2",
                                    "vcpus": "2",
                                    "ram": 4096,
                                    "os_extra_specs": {"cond:operation:az": "la-south-2a(normal)"},
                                }
                            ]
                        }
                    }
                if operation == "create_servers":
                    return {
                        "service": "ecs",
                        "region": "la-south-2",
                        "response": {"job_id": "job-1"},
                    }
            raise AssertionError((self.service_name, operation))

    monkeypatch.setattr(
        service_factory,
        "get_resolved_sdk_service",
        lambda service_name, *args, **kwargs: FakeWorkflowService(service_name),
    )

    async with create_connected_server_and_client_session(
        server.mcp, raise_exceptions=True
    ) as session:
        result = await session.call_tool("ecs_create_vm", {"region": "la-south-2"})

    assert result.isError is False
    assert result.structuredContent["created"] is True
    assert result.structuredContent["job_id"] == "job-1"


@pytest.mark.anyio
async def test_mcp_session_can_call_ssh_tool_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(service_factory, "get_ssh_service", lambda: FakeSshService())
    ssh_server = server.create_server(toolsets="default,ssh")

    async with create_connected_server_and_client_session(
        ssh_server, raise_exceptions=True
    ) as session:
        result = await session.call_tool(
            "ssh_exec_command",
            {"host": "10.0.0.10", "username": "root", "command": "id"},
        )

    assert result.isError is False
    assert result.structuredContent["exit_status"] == 0

