"""HTTP input shapes. Business rules live in the Studio services."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .legacy_paths import MAX_FILE_BYTES
from .job_inputs import BOUND_ROOT_PATTERN

ObjectID = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Provider = Literal["local", "pixiv", "fanbox"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class SourceInput(Input):
    provider: Provider
    creator_id: str = Field(min_length=1, max_length=256)
    source_id: str = Field(min_length=1, max_length=256)
    title: str = Field(min_length=1, max_length=500)
    text: str = Field(min_length=1, max_length=MAX_FILE_BYTES)
    metadata: dict = Field(default_factory=dict)


class SegmentEdit(Input):
    text: str = Field(min_length=1, max_length=MAX_FILE_BYTES)
    expected_version_id: ObjectID


class VersionRestore(Input):
    version_id: ObjectID
    expected_version_id: ObjectID | None


class AgentResult(Input):
    schema_version: int = Field(strict=True, ge=1, le=1)
    bundle_id: ObjectID
    document_id: ObjectID
    revision_id: ObjectID
    base_version_id: ObjectID | None
    translations: list[str]
    producer: str | dict


class GlossaryEntry(Input):
    source: str = Field(max_length=4096)
    target: str = Field(max_length=4096)
    scope: Literal["global", "creator"]
    creator_id: str | None = Field(default=None, max_length=256)
    provider: Provider | None = None
    legacy: dict | None = None


class GlossaryInput(Input):
    items: list[GlossaryEntry]
    expected_revision_id: ObjectID


class JobInput(Input):
    kind: Literal["import", "download", "translate", "package", "upload", "pixiv_sync"]
    payload: dict
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=256)


class ImportSelection(Input):
    root_id: str = Field(pattern=BOUND_ROOT_PATTERN)
    relative_path: str = Field(default="", max_length=4096)


class TxtUpload(Input):
    filename: str = Field(min_length=1, max_length=500)
    text: str = Field(min_length=1, max_length=MAX_FILE_BYTES)
