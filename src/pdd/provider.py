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

    def list_files(
        self, *, folder_id: str | None, page_size: int, page_token: str | None
    ) -> FilePage:
        """List immediate child files and folders, hiding internal metadata objects."""
        ...

    def search_files(
        self,
        query: str,
        *,
        exact: bool,
        folder_id: str | None,
        page_size: int,
        page_token: str | None,
    ) -> FilePage:
        """Search files by name, optionally limiting matches to one parent folder."""
        ...

    def describe(self, file_id: str) -> FileDetails:
        """Return file information and its optional user metadata."""
        ...

    def download(self, file_id: str, target: BinaryIO) -> FileInfo:
        """Write original bytes to the supplied stream. Leave the stream open."""
        ...

    def create_folder(self, name: str, *, folder_id: str | None) -> FileDetails:
        """Create a subfolder, optionally inside a parent folder, and return its information."""
        ...

    def rename(self, file_id: str, name: str) -> FileDetails:
        """Rename a file or folder and return its updated information."""
        ...

    def move(self, file_id: str, folder_id: str) -> FileDetails:
        """Move a file or folder into another folder and return its updated information."""
        ...

    def delete(self, file_id: str) -> FileInfo:
        """Permanently delete a file or folder and return its former information."""
        ...
