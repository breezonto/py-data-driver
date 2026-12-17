"""Shared operations and input validation for every transport."""

import json
import mimetypes
import os
import tempfile
from pathlib import Path
from typing import BinaryIO, Self

from .config import Settings
from .models import (
    Conflict,
    FileDetails,
    FileInfo,
    FilePage,
    InvalidInput,
    Metadata,
    TooLarge,
)
from .provider import StorageProvider


def parse_metadata(data: str | bytes, limit: int) -> Metadata:
    try:
        raw = data.encode("utf-8") if isinstance(data, str) else data
        if len(raw) > limit:
            raise TooLarge(f"JSON metadata exceeds {limit} bytes.")
        value = json.loads(raw.decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("expected an object")
        # Reject non-JSON numbers and invalid Unicode accepted by some parsers.
        metadata_bytes(value, limit)
        return value
    except (ValueError, RecursionError) as exc:
        raise InvalidInput("Metadata must be a valid UTF-8 JSON object.") from exc


def metadata_bytes(value: Metadata, limit: int) -> bytes:
    try:
        if not isinstance(value, dict):
            raise ValueError("expected an object")
        data = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        raw = data.encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise InvalidInput("Metadata must be a valid UTF-8 JSON object.") from exc
    if len(raw) > limit:
        raise TooLarge(f"JSON metadata exceeds {limit} bytes.")
    return raw


class DataDriver:
    def __init__(self, provider: StorageProvider, settings: Settings | None = None):
        self.provider = provider
        self.settings = settings or Settings()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.provider.close()

    def upload(
        self,
        source: BinaryIO,
        *,
        name: str,
        metadata: Metadata | None = None,
        mime_type: str | None = None,
    ) -> FileDetails:
        self._validate_name(name)
        source.seek(0, os.SEEK_END)
        if source.tell() > self.settings.max_upload_bytes:
            raise TooLarge(f"File exceeds {self.settings.max_upload_bytes} bytes.")
        source.seek(0)
        raw = (
            metadata_bytes(metadata, self.settings.max_metadata_bytes)
            if metadata is not None
            else None
        )
        return self.provider.upload(
            source,
            name=name,
            mime_type=mime_type or mimetypes.guess_type(name)[0] or "application/octet-stream",
            metadata_json=raw,
        )

    def upload_path(self, source: Path, metadata_path: Path | None = None) -> FileDetails:
        if not source.is_file():
            raise InvalidInput("The upload source must be a regular file.")
        metadata = None
        if metadata_path is not None:
            if not metadata_path.is_file():
                raise InvalidInput("The metadata source must be a regular file.")
            limit = self.settings.max_metadata_bytes
            with metadata_path.open("rb") as stream:
                metadata = parse_metadata(stream.read(limit + 1), limit)
        with source.open("rb") as stream:
            return self.upload(stream, name=source.name, metadata=metadata)

    def list_files(
        self, *, folder_id: str | None = None, page_size: int = 100, page_token: str | None = None
    ) -> FilePage:
        self._validate_page_size(page_size)
        return self.provider.list_files(
            folder_id=folder_id, page_size=page_size, page_token=page_token
        )

    def search_files(
        self,
        query: str,
        *,
        exact: bool = False,
        folder_id: str | None = None,
        page_size: int = 100,
        page_token: str | None = None,
    ) -> FilePage:
        if not query.strip():
            raise InvalidInput("A filename search query is required.")
        self._validate_page_size(page_size)
        return self.provider.search_files(
            query, exact=exact, folder_id=folder_id, page_size=page_size, page_token=page_token
        )

    @staticmethod
    def _validate_page_size(page_size: int) -> None:
        if not 1 <= page_size <= 100:
            raise InvalidInput("page_size must be between 1 and 100.")

    def describe(self, file_id: str) -> FileDetails:
        return self.provider.describe(self._file_id(file_id))

    def download(self, file_id: str, target: BinaryIO) -> FileInfo:
        return self.provider.download(self._file_id(file_id), target)

    def download_path(
        self, file_id: str, destination: Path, *, overwrite: bool = False
    ) -> FileInfo:
        if not overwrite and (destination.exists() or destination.is_symlink()):
            raise Conflict(f"Destination already exists: {destination}")
        with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
            temporary = Path(stream.name)
            try:
                info = self.download(file_id, stream)
                stream.close()
                if overwrite:
                    temporary.replace(destination)
                else:
                    try:
                        os.link(temporary, destination)
                    except FileExistsError as exc:
                        raise Conflict(f"Destination already exists: {destination}") from exc
                return info
            finally:
                stream.close()
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _file_id(file_id: str) -> str:
        if not file_id.strip():
            raise InvalidInput("A file ID is required.")
        return file_id

    @staticmethod
    def _validate_name(name: str) -> None:
        if (
            not name.strip()
            or name in {".", ".."}
            or any(char in name for char in ("/", "\\"))
            or any(ord(char) < 32 or ord(char) == 127 for char in name)
        ):
            raise InvalidInput("Provide a plain name with no path or control characters.")

    def create_folder(self, name: str, *, folder_id: str | None = None) -> FileDetails:
        self._validate_name(name)
        if folder_id is not None:
            self._file_id(folder_id)
        return self.provider.create_folder(name, folder_id=folder_id)

    def rename(self, file_id: str, name: str) -> FileDetails:
        self._validate_name(name)
        return self.provider.rename(self._file_id(file_id), name)

    def move(self, file_id: str, folder_id: str) -> FileDetails:
        return self.provider.move(self._file_id(file_id), self._file_id(folder_id))

    def delete(self, file_id: str) -> FileInfo:
        return self.provider.delete(self._file_id(file_id))
