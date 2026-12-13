"""Contract implemented by storage adapters."""

from typing import BinaryIO, Protocol

from .models import FileDetails, FileInfo, FilePage


class StorageProvider(Protocol):
    def close(self) -> None:
        """Release provider-owned resources."""
        ...

    def upload(
        self, source: BinaryIO, *, name: str, mime_type: str, metadata_json: bytes | None
    ) -> FileDetails:
        """Create a file from a seekable stream at offset zero, with optional UTF-8 metadata."""
        ...

    def list_files(self, *, page_size: int, page_token: str | None) -> FilePage:
        """List data files. Exclude provider-specific metadata objects."""
        ...

    def search_files(
        self, query: str, *, exact: bool, page_size: int, page_token: str | None
    ) -> FilePage:
        """Search filenames by prefix or exact name within the list scope."""
        ...

    def describe(self, file_id: str) -> FileDetails:
        """Return file information and its optional user metadata."""
        ...

    def download(self, file_id: str, target: BinaryIO) -> FileInfo:
        """Write original bytes to the supplied stream. Leave the stream open."""
        ...
