"""Provider-neutral types and error codes."""

from datetime import datetime
from typing import ClassVar

from pydantic import BaseModel, JsonValue

Metadata = dict[str, JsonValue]


class FileInfo(BaseModel):
    id: str
    name: str
    mime_type: str
    size_bytes: int | None = None
    modified_at: datetime | None = None
    has_metadata: bool = False
    is_folder: bool = False


class FileDetails(FileInfo):
    metadata: Metadata | None = None


class FilePage(BaseModel):
    items: list[FileInfo]
    next_page_token: str | None = None


class PddError(Exception):
    code: ClassVar[str] = "pdd_error"


class InvalidInput(PddError):
    code = "invalid_input"


class TooLarge(PddError):
    code = "too_large"


class NotFound(PddError):
    code = "not_found"


class Conflict(PddError):
    code = "conflict"


class AuthRequired(PddError):
    code = "auth_required"


class PermissionDenied(PddError):
    code = "permission_denied"


class UnsupportedFile(PddError):
    code = "unsupported_file"


class ProviderError(PddError):
    code = "provider_error"


class ConfigurationError(PddError):
    code = "configuration_error"
