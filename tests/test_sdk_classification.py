from __future__ import annotations

import pytest
from huaweicloudsdkcce.v3 import CceClient
from huaweicloudsdkdas.v3 import DasClient
from huaweicloudsdkdbss.v1 import DbssClient
from huaweicloudsdkdms.v2 import DmsClient
from huaweicloudsdkecs.v2 import EcsClient
from huaweicloudsdklts.v2 import LtsClient
from huaweicloudsdksmn.v2 import SmnClient
from huaweicloudsdkworkspace.v2 import WorkspaceClient

from mcp_hwc.core.sdk_classification import (
    READ_ONLY_POST_ALLOWLIST,
    OperationClassification,
    classify_operation,
    extract_http_method,
    is_read_only_operation,
)


class _DummyClient:
    @classmethod
    def _list_items_http_info(cls, request: object) -> dict[str, object]:
        raise AssertionError("helper must never be called")  # pragma: no cover

    @classmethod
    def _head_object_http_info(cls, request: object) -> dict[str, object]:
        return {"method": "head", "resource_path": "/items"}

    @classmethod
    def _get_reset_token_http_info(cls, request: object) -> dict[str, object]:
        return {"method": "GET", "resource_path": "/items/reset"}

    @classmethod
    def _clear_bucket_http_info(cls, request: object) -> dict[str, object]:
        return {"method": "delete", "resource_path": "/items"}

    @classmethod
    def _remove_item_http_info(cls, request: object) -> dict[str, object]:
        return {"method": "POST", "resource_path": "/items/remove"}

    @classmethod
    def _list_broken_http_info(cls, request: object) -> dict[str, object]:
        return {"resource_path": "/broken"}

    def _legacy_get_with_http_info(self, request: object) -> object:
        return self.call_api(resource_path="/legacy", method="get")


def test_operation_classification_is_frozen_dataclass() -> None:
    classification = OperationClassification("GET", "read", "api_read")
    assert classification.http_method == "GET"
    assert classification.access_level == "read"
    assert classification.recommended_tool == "api_read"
    with pytest.raises(AttributeError):
        classification.access_level = "write"  # type: ignore[misc]


def test_extract_http_method_never_invokes_helper_and_handles_missing_or_unparseable() -> None:
    # AST-only inspection must not execute the helper body.
    assert extract_http_method(_DummyClient, "list_items") is None
    assert extract_http_method(_DummyClient, "head_object") == "HEAD"
    assert extract_http_method(_DummyClient, "list_broken") is None
    assert extract_http_method(_DummyClient, "missing_op") is None

    # Dynamically created callable with no inspectable source fails closed.
    class _DynamicClient:
        _list_dynamic_http_info = staticmethod(lambda req: {"method": "GET"})

    # Even if lambda source is unavailable or lacks a dict/call, fail closed if unparseable
    # or extract if inspectable; missing/C-builtin always returns None.
    _DynamicClient._list_c_http_info = len  # type: ignore[attr-defined]
    assert extract_http_method(_DynamicClient, "list_c") is None
    assert classify_operation("dummy", "v1", _DynamicClient, "list_c") == OperationClassification(
        "UNKNOWN", "write", "api_write"
    )
    assert is_read_only_operation("dummy", "v1", _DynamicClient, "list_c") is False


def test_unit_classification_rules() -> None:
    # Missing _http_info -> fail-closed
    assert classify_operation("dummy", "v1", _DummyClient, "missing_op") == (
        OperationClassification("UNKNOWN", "write", "api_write")
    )
    assert is_read_only_operation("dummy", "v1", _DummyClient, "missing_op") is False

    # HEAD + read-only prefix -> read
    assert classify_operation("dummy", "v1", _DummyClient, "head_object") == (
        OperationClassification("HEAD", "read", "api_read")
    )
    assert is_read_only_operation("dummy", "v1", _DummyClient, "head_object") is True

    # GET + read-only prefix + mutating token -> blocked from read
    assert classify_operation("dummy", "v1", _DummyClient, "get_reset_token") == (
        OperationClassification("GET", "write", "api_write")
    )
    assert is_read_only_operation("dummy", "v1", _DummyClient, "get_reset_token") is False

    # DELETE HTTP method regardless of prefix -> destructive
    assert classify_operation("dummy", "v1", _DummyClient, "clear_bucket") == (
        OperationClassification("DELETE", "destructive", "api_write")
    )

    # POST + destructive prefix -> destructive
    assert classify_operation("dummy", "v1", _DummyClient, "remove_item") == (
        OperationClassification("POST", "destructive", "api_write")
    )

    # _with_http_info fallback extraction works and still enforces prefix check
    assert extract_http_method(_DummyClient, "legacy_get") == "GET"
    assert classify_operation("dummy", "v1", _DummyClient, "legacy_get") == (
        OperationClassification("GET", "write", "api_write")
    )


@pytest.mark.parametrize(
    ("service", "version", "client_class", "operation", "expected"),
    [
        # Dangerous GETs blocked from api_read
        (
            "workspace",
            "v2",
            WorkspaceClient,
            "reset_random_password",
            OperationClassification("GET", "write", "api_write"),
        ),
        (
            "das",
            "v3",
            DasClient,
            "delete_binlog_task",
            OperationClassification("GET", "destructive", "api_write"),
        ),
        (
            "cce",
            "v3",
            CceClient,
            "sync_node",
            OperationClassification("GET", "write", "api_write"),
        ),
        (
            "dms",
            "v2",
            DmsClient,
            "consume_messages",
            OperationClassification("GET", "write", "api_write"),
        ),
        (
            "smn",
            "v2",
            SmnClient,
            "subscribe_topic",
            OperationClassification("GET", "write", "api_write"),
        ),
        (
            "dbss",
            "v1",
            DbssClient,
            "set_audit_auto_backup_template",
            OperationClassification("GET", "write", "api_write"),
        ),
        # Mutating / destructive POSTs blocked from api_read
        (
            "ecs",
            "v2",
            EcsClient,
            "show_server_remote_console",
            OperationClassification("POST", "write", "api_write"),
        ),
        (
            "ecs",
            "v2",
            EcsClient,
            "delete_servers",
            OperationClassification("POST", "destructive", "api_write"),
        ),
        # Legitimate GET read
        (
            "ecs",
            "v2",
            EcsClient,
            "list_servers_details",
            OperationClassification("GET", "read", "api_read"),
        ),
        # READ_ONLY_POST_ALLOWLIST entries
        (
            "lts",
            "v2",
            LtsClient,
            "list_logs",
            OperationClassification("POST", "read", "api_read"),
        ),
        (
            "ecs",
            "v2",
            EcsClient,
            "list_servers_by_tag",
            OperationClassification("POST", "read", "api_read"),
        ),
    ],
)
def test_real_sdk_operation_classifications(
    service: str,
    version: str,
    client_class: type,
    operation: str,
    expected: OperationClassification,
) -> None:
    result = classify_operation(service, version, client_class, operation)
    assert result == expected
    assert is_read_only_operation(service, version, client_class, operation) is (
        expected.access_level == "read"
    )


def test_dms_v2_with_http_info_extraction() -> None:
    assert not hasattr(DmsClient, "_consume_messages_http_info")
    assert hasattr(DmsClient, "_consume_messages_with_http_info")
    assert extract_http_method(DmsClient, "consume_messages") == "GET"
    assert extract_http_method(DmsClient, "list_queues") == "GET"
    assert is_read_only_operation("dms", "v2", DmsClient, "list_queues") is True
    assert is_read_only_operation("dms", "v2", DmsClient, "consume_messages") is False


def test_read_only_post_allowlist_entries_checked_in_unit_suite() -> None:
    assert ("lts", "v2", "list_logs") in READ_ONLY_POST_ALLOWLIST
    assert ("ecs", "v2", "list_servers_by_tag") in READ_ONLY_POST_ALLOWLIST
