from __future__ import annotations

from typing import Annotated

from mcp.types import ToolAnnotations
from pydantic import Field

from mcp_hwc.core import service_factory
from mcp_hwc.core.tool_registry import ToolRegistry
from mcp_hwc.schemas.outputs import (
    BucketListOutput,
    BucketMutationOutput,
    ObjectDownloadOutput,
    ObjectGetOutput,
    ObjectListOutput,
    ObjectMutationOutput,
)

_OBJECT_ROW_NOISE = frozenset({"owner_id", "owner_name"})

_RO_CLOUD = ToolAnnotations(
    readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True
)
_WRITE_IDEMPOTENT_CLOUD = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True
)
_DESTRUCTIVE_IDEMPOTENT_CLOUD = ToolAnnotations(
    readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=True
)


def obs_list_buckets(
    bucket_name: Annotated[
        str | None,
        Field(description="Check one bucket instead of listing all."),
    ] = None,
) -> BucketListOutput:
    """List OBS buckets or inspect one bucket's existence and region."""

    def run() -> dict[str, object]:
        svc = service_factory.get_obs_service()
        if not bucket_name:
            return svc.list_buckets()
        head = svc.head_bucket(bucket_name=bucket_name)
        return {
            "bucket_count": 1,
            "endpoint": head.get("endpoint"),
            "buckets": [
                {
                    "name": bucket_name,
                    "location": head.get("region"),
                    "endpoint": head.get("endpoint"),
                }
            ],
        }

    return BucketListOutput.model_validate(service_factory._run_tool_call(run))


def obs_create_bucket(
    bucket_name: Annotated[
        str,
        Field(description="Globally unique bucket name."),
    ],
    region: Annotated[
        str,
        Field(description="Region code or alias."),
    ],
) -> BucketMutationOutput:
    """Create a new OBS bucket in the specified region."""
    result = service_factory._run_tool_call(
        lambda: service_factory.get_obs_service().create_bucket(
            bucket_name=bucket_name,
            region=region,
        )
    )
    return BucketMutationOutput.model_validate(result)


def obs_list_objects(
    bucket_name: Annotated[
        str,
        Field(description="Bucket name."),
    ],
    prefix: Annotated[
        str | None,
        Field(description="Key prefix filter."),
    ] = None,
    max_keys: Annotated[
        int,
        Field(description="Max keys (1-1000).", ge=1, le=1000),
    ] = 100,
    marker: Annotated[
        str | None,
        Field(description="Pagination marker."),
    ] = None,
    region: Annotated[
        str | None,
        Field(description="Region override."),
    ] = None,
) -> ObjectListOutput:
    """List objects in an OBS bucket with optional prefix and pagination."""
    result = service_factory._run_tool_call(
        lambda: service_factory.get_obs_service().list_objects(
            bucket_name=bucket_name,
            prefix=prefix,
            max_keys=max_keys,
            marker=marker,
            region=region,
        )
    )
    # Owner is the same for every row of a bucket and null fields carry nothing.
    result["objects"] = [
        {k: v for k, v in obj.items() if v is not None and k not in _OBJECT_ROW_NOISE}
        for obj in result.get("objects", [])
    ]
    return ObjectListOutput.model_validate(result)


def obs_get_object(
    bucket_name: Annotated[
        str,
        Field(description="Bucket name."),
    ],
    object_key: Annotated[
        str,
        Field(description="Object key."),
    ],
    include_content: Annotated[
        bool,
        Field(description="Include UTF-8 text (false=metadata only)."),
    ] = True,
    version_id: Annotated[
        str | None,
        Field(description="Object version ID."),
    ] = None,
    region: Annotated[
        str | None,
        Field(description="Region override."),
    ] = None,
) -> ObjectGetOutput:
    """Read text content or metadata of an OBS object without writing local files."""

    def run() -> dict[str, object]:
        svc = service_factory.get_obs_service()
        if not include_content:
            return svc.head_object(
                bucket_name=bucket_name,
                object_key=object_key,
                version_id=version_id,
                region=region,
            )
        raw = svc.get_object_text(
            bucket_name=bucket_name,
            object_key=object_key,
            region=region,
        )
        return {
            "bucket": raw.get("bucket", bucket_name),
            "key": raw.get("key", object_key),
            "content": raw.get("text"),
            "content_length": raw.get("size_bytes"),
        }

    return ObjectGetOutput.model_validate(service_factory._run_tool_call(run))


def obs_put_object(
    bucket_name: Annotated[
        str,
        Field(description="Bucket name."),
    ],
    object_key: Annotated[
        str | None,
        Field(description="Key (defaults to filename for source_path)."),
    ] = None,
    content: Annotated[
        str | None,
        Field(description="Inline text (exclusive with source_path)."),
    ] = None,
    source_path: Annotated[
        str | None,
        Field(description="Local file path (exclusive with content)."),
    ] = None,
    region: Annotated[
        str | None,
        Field(description="Region override."),
    ] = None,
) -> ObjectMutationOutput:
    """Upload inline text or a local file to an OBS bucket (overwrites existing key)."""

    def run() -> dict[str, object]:
        if (content is None and source_path is None) or (
            content is not None and source_path is not None
        ):
            raise ValueError("Provide exactly one of content or source_path")
        svc = service_factory.get_obs_service()
        if source_path is not None:
            res = svc.upload_file(
                bucket_name=bucket_name,
                source_path=source_path,
                object_key=object_key,
                region=region,
            )
            return {**res, "uploaded": True}
        if not object_key:
            raise ValueError("object_key is required when uploading inline content")
        res = svc.put_text_object(
            bucket_name=bucket_name,
            object_key=object_key,
            content=content,
            region=region,
        )
        return {**res, "uploaded": True}

    return ObjectMutationOutput.model_validate(service_factory._run_tool_call(run))


def obs_download_object(
    bucket_name: Annotated[
        str,
        Field(description="Bucket name."),
    ],
    object_key: Annotated[
        str,
        Field(description="Object key."),
    ],
    destination_path: Annotated[
        str,
        Field(description="Local path to write."),
    ],
    region: Annotated[
        str | None,
        Field(description="Region override."),
    ] = None,
) -> ObjectDownloadOutput:
    """Download an OBS object to a local file path."""
    result = service_factory._run_tool_call(
        lambda: service_factory.get_obs_service().download_object(
            bucket_name=bucket_name,
            object_key=object_key,
            destination_path=destination_path,
            region=region,
        )
    )
    return ObjectDownloadOutput.model_validate(result)


def obs_delete_resource(
    bucket_name: Annotated[
        str,
        Field(description="Bucket name."),
    ],
    object_key: Annotated[
        str | None,
        Field(description="Object key (omit to delete empty bucket)."),
    ] = None,
    version_id: Annotated[
        str | None,
        Field(description="Object version ID."),
    ] = None,
    region: Annotated[
        str | None,
        Field(description="Region override."),
    ] = None,
) -> BucketMutationOutput:
    """Permanently delete an OBS object or an empty OBS bucket."""

    def run() -> dict[str, object]:
        svc = service_factory.get_obs_service()
        if object_key:
            return svc.delete_object(
                bucket_name=bucket_name,
                object_key=object_key,
                version_id=version_id,
                region=region,
            )
        return svc.delete_bucket(bucket_name=bucket_name, region=region)

    return BucketMutationOutput.model_validate(service_factory._run_tool_call(run))


def register_obs_tools(registry: ToolRegistry) -> None:
    registry.tool(
        "storage",
        name="obs_list_buckets",
        title="List OBS Buckets",
        annotations=_RO_CLOUD,
    )(obs_list_buckets)
    registry.tool(
        "storage",
        name="obs_create_bucket",
        title="Create OBS Bucket",
        annotations=_WRITE_IDEMPOTENT_CLOUD,
    )(obs_create_bucket)
    registry.tool(
        "storage",
        name="obs_list_objects",
        title="List OBS Objects",
        annotations=_RO_CLOUD,
    )(obs_list_objects)
    registry.tool(
        "storage",
        name="obs_get_object",
        title="Get OBS Object",
        annotations=_RO_CLOUD,
    )(obs_get_object)
    registry.tool(
        "storage",
        name="obs_put_object",
        title="Upload OBS Object",
        annotations=_DESTRUCTIVE_IDEMPOTENT_CLOUD,
    )(obs_put_object)
    registry.tool(
        "storage",
        name="obs_download_object",
        title="Download OBS Object",
        annotations=_DESTRUCTIVE_IDEMPOTENT_CLOUD,
    )(obs_download_object)
    registry.tool(
        "storage",
        name="obs_delete_resource",
        title="Delete OBS Resource",
        annotations=_DESTRUCTIVE_IDEMPOTENT_CLOUD,
    )(obs_delete_resource)
