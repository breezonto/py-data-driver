import json
from typing import BinaryIO

import pytest

from pdd import DataDriver, FileDetails, FileInfo, FilePage, Settings
from pdd.models import NotFound


class MemoryProvider:
    def __init__(self):
        self.items: dict[str, tuple[FileDetails, bytes]] = {}
        self.parents: dict[str, str] = {}

    def close(self):
        pass

    def upload(self, source: BinaryIO, *, name, mime_type, metadata_json):
        content = source.read()
        info = FileDetails(
            id=str(len(self.items) + 1),
            name=name,
            mime_type=mime_type,
            size_bytes=len(content),
            has_metadata=metadata_json is not None,
            metadata=json.loads(metadata_json) if metadata_json is not None else None,
        )
        self.items[info.id] = (info, content)
        return info

    def list_files(self, *, folder_id, page_size, page_token):
        children = [
            details
            for details, _ in self.items.values()
            if self.parents.get(details.id) == folder_id
        ]
        return self._page(children, page_size, page_token)

    def search_files(self, query, *, exact, folder_id, page_size, page_token):
        matches = [
            details
            for details, _ in self.items.values()
            if not details.is_folder
            and (folder_id is None or self.parents.get(details.id) == folder_id)
            and (details.name == query if exact else details.name.startswith(query))
        ]
        return self._page(matches, page_size, page_token)

    @staticmethod
    def _page(matches, page_size, page_token):
        start = int(page_token or 0)
        end = start + page_size
        return FilePage(
            items=[FileInfo(**details.model_dump()) for details in matches[start:end]],
            next_page_token=str(end) if end < len(matches) else None,
        )

    def describe(self, file_id):
        if file_id not in self.items:
            raise NotFound("File is missing.")
        return self.items[file_id][0]

    def download(self, file_id, target):
        info = self.describe(file_id)
        target.write(self.items[file_id][1])
        return FileInfo(**info.model_dump())


@pytest.fixture
def driver(tmp_path):
    return DataDriver(MemoryProvider(), Settings(mcp_stage=tmp_path))
