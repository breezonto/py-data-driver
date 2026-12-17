import io
import json
from email import policy
from email.parser import BytesParser
from urllib.parse import parse_qs

import httpx
import pytest

from pdd import DataDriver, Settings
from pdd.models import AuthRequired, InvalidInput, ProviderError, UnsupportedFile
from pdd.providers.google_drive import DriveAuth, GoogleDriveProvider

_UPLOAD = "/upload/drive/v3/files"
_FILES = "/drive/v3/files"


def _file(file_id, *, name="sample.bin", mime="application/octet-stream", props=None, size=3):
    return {
        "id": file_id,
        "name": name,
        "mimeType": mime,
        "size": str(size),
        "appProperties": props or {},
        "modifiedTime": "2026-12-13T10:00:00Z",
    }


def _parse_parts(request):
    headers = ("Content-Type: " + request.headers["Content-Type"] + "\r\n\r\n").encode()
    message = BytesParser(policy=policy.default).parsebytes(headers + request.content)
    descriptor, media = list(message.iter_parts())
    return json.loads(descriptor.get_payload(decode=True)), media.get_payload(decode=True)


def test_drive_upload_list_describe_and_download():
    objects = {}
    listing_url = None

    def respond(request):
        nonlocal listing_url
        if request.method == "POST":
            assert request.url.path == _UPLOAD
            assert request.url.params["uploadType"] == "multipart"
            body, media = _parse_parts(request)
            assert body["parents"] == ["parent"]
            properties = body["appProperties"]
            identifier = "sidecar" if properties.get("pdd_kind") == "metadata" else "data"
            mime = "application/json" if identifier == "sidecar" else "application/octet-stream"
            info = _file(identifier, name=body["name"], mime=mime, props=properties)
            objects[identifier] = info, media
            return httpx.Response(200, json=info)
        if request.url.path == _FILES:
            listing_url = request.url
            return httpx.Response(
                200, json={"files": [objects["data"][0]], "nextPageToken": "next"}
            )
        identifier = request.url.path.rsplit("/", 1)[-1]
        info, media = objects[identifier]
        if request.url.params.get("alt") == "media":
            return httpx.Response(200, content=media)
        return httpx.Response(200, json=info)

    settings = Settings(google_folder_id="parent", google_shared_drive_id="shared")
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        driver = DataDriver(GoogleDriveProvider(settings, http), settings)
        info = driver.upload(io.BytesIO(b"xyz"), name="sample.bin", metadata={"label": "á"})
        assert info.id == "data"
        assert objects["data"][0]["appProperties"]["pdd_metadata"] == "sidecar"
        assert driver.describe("data").metadata == {"label": "á"}
        page = driver.list_files(page_size=1, page_token="opaque")
        assert page.items[0].has_metadata and page.next_page_token == "next"
        assert listing_url.params["corpora"] == "drive"
        assert listing_url.params["pageToken"] == "opaque"
        assert "'parent' in parents" in listing_url.params["q"]
        assert "not appProperties has" in listing_url.params["q"]
        assert "mimeType !=" not in listing_url.params["q"]
        assert listing_url.params["orderBy"] == "name"
        output = io.BytesIO()
        assert driver.download("data", output).size_bytes == 3
        assert output.getvalue() == b"xyz"


def test_drive_list_root_and_browse_folder():
    def respond(request):
        q = request.url.params["q"]
        if "'root' in parents" in q:
            file = _file("kg", name="KG", mime="application/vnd.google-apps.folder")
            file.pop("size")
        else:
            assert "'kg' in parents" in q
            file = _file("graph", name="graph.ttl")
        assert "mimeType !=" not in q
        return httpx.Response(200, json={"files": [file]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        driver = DataDriver(GoogleDriveProvider(Settings(), http))
        folder = driver.list_files().items[0]
        assert folder.name == "KG" and folder.is_folder and folder.size_bytes is None
        child = driver.list_files(folder_id=folder.id).items[0]
        assert child.name == "graph.ttl" and not child.is_folder
        with pytest.raises(InvalidInput, match="folder ID"):
            driver.list_files(folder_id="kg?dmr=1")


@pytest.mark.parametrize(("exact", "operator"), [(False, "contains"), (True, "=")])
def test_drive_filename_search_escapes_query_and_keeps_scope(exact, operator):
    def respond(request):
        assert request.url.path == _FILES
        params = request.url.params
        assert params["q"] == (
            "trashed = false"
            " and not appProperties has { key='pdd_kind' and value='metadata' }"
            " and 'parent' in parents"
            " and mimeType != 'application/vnd.google-apps.folder'"
            rf" and name {operator} 'team\'s\\report'"
        )
        assert params["pageToken"] == "search-page"
        assert params["pageSize"] == "5"
        assert params["driveId"] == "shared"
        return httpx.Response(
            200, json={"files": [_file("match")], "nextPageToken": "more-matches"}
        )

    settings = Settings(google_folder_id="parent", google_shared_drive_id="shared")
    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        driver = DataDriver(GoogleDriveProvider(settings, http), settings)
        page = driver.search_files(
            "team's\\report", exact=exact, page_size=5, page_token="search-page"
        )
    assert page.items[0].id == "match"
    assert page.next_page_token == "more-matches"


def test_drive_resumable_probes_server_offset_after_failure(monkeypatch):
    monkeypatch.setattr("pdd.providers.google_drive._MULTIPART_LIMIT", 4)
    monkeypatch.setattr("pdd.providers.google_drive._CHUNK", 4)
    sent = []

    def respond(request):
        if request.method == "POST":
            assert request.url.params["uploadType"] == "resumable"
            return httpx.Response(
                200,
                headers={
                    "Location": "https://www.googleapis.com/upload/drive/v3/files?upload_id=session"
                },
            )
        sent.append((request.headers["Content-Range"], request.content))
        if len(sent) == 1:
            return httpx.Response(503)
        if len(sent) == 2:
            return httpx.Response(308, headers={"Range": "bytes=0-1"})
        if len(sent) == 3:
            return httpx.Response(308, headers={"Range": "bytes=0-5"})
        return httpx.Response(200, json=_file("uploaded", size=7))

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        driver = DataDriver(GoogleDriveProvider(Settings(), http))
        assert driver.upload(io.BytesIO(b"0123456"), name="sample.bin").id == "uploaded"
    assert sent == [
        ("bytes 0-3/7", b"0123"),
        ("bytes */7", b""),
        ("bytes 2-5/7", b"2345"),
        ("bytes 6-6/7", b"6"),
    ]


def test_bad_session_url_never_receives_file_or_token(monkeypatch):
    monkeypatch.setattr("pdd.providers.google_drive._MULTIPART_LIMIT", 0)

    def respond(request):
        assert request.method == "POST"
        return httpx.Response(200, headers={"Location": "https://example.com/session"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        driver = DataDriver(GoogleDriveProvider(Settings(), http))
        with pytest.raises(ProviderError, match="unexpected"):
            driver.upload(io.BytesIO(b"x"), name="sample.bin")


def test_drive_native_document_has_no_binary_download():
    def respond(request):
        assert request.url.params.get("alt") is None
        return httpx.Response(200, json=_file("doc", mime="application/vnd.google-apps.document"))

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        driver = DataDriver(GoogleDriveProvider(Settings(), http))
        with pytest.raises(UnsupportedFile):
            driver.download("doc", io.BytesIO())


def test_oauth_refresh_cached_and_uses_fixed_google_endpoint(tmp_path, monkeypatch):
    path = tmp_path / "adc.json"
    path.write_text(
        json.dumps(
            {
                "type": "authorized_user",
                "client_id": "id",
                "client_secret": "secret",
                "refresh_token": "refresh",
                "token_uri": "https://example.com",
            }
        )
    )
    calls = []

    def post(url, **kwargs):
        calls.append(url)
        assert parse_qs(str(httpx.Request("POST", url, data=kwargs["data"]).content, "ascii"))[
            "grant_type"
        ] == ["refresh_token"]
        return httpx.Response(200, json={"access_token": "new", "expires_in": 3600})

    def respond(request):
        assert request.headers["Authorization"] == "Bearer new"
        return httpx.Response(200, json={"files": []})

    monkeypatch.setattr(httpx, "post", post)
    settings = Settings(google_credentials=path)
    with httpx.Client(transport=httpx.MockTransport(respond), auth=DriveAuth(settings)) as http:
        driver = DataDriver(GoogleDriveProvider(settings, http), settings)
        driver.list_files()
        driver.list_files()
    assert calls == ["https://oauth2.googleapis.com/token"]


def test_missing_credentials_yields_actionable_error():
    with DataDriver(GoogleDriveProvider(Settings())) as driver:
        with pytest.raises(AuthRequired, match="PDD_GOOGLE_CREDENTIALS"):
            driver.list_files()


def test_drive_create_folder_rename_move_and_delete():
    def respond(request):
        method, path = request.method, request.url.path
        if method == "POST" and path == _FILES:
            body = json.loads(request.content)
            assert body == {
                "name": "KG",
                "mimeType": "application/vnd.google-apps.folder",
                "parents": ["parent"],
            }
            return httpx.Response(
                200, json=_file("folder", name="KG", mime="application/vnd.google-apps.folder")
            )
        if method == "GET" and path == f"{_FILES}/file":
            return httpx.Response(
                200, json={**_file("file", name="sample.txt"), "parents": ["old"]}
            )
        if method == "PATCH" and path == f"{_FILES}/file":
            if "addParents" in request.url.params:
                assert request.url.params["addParents"] == "dest"
                assert request.url.params["removeParents"] == "old"
                return httpx.Response(200, json=_file("file", name="sample.txt"))
            assert json.loads(request.content) == {"name": "renamed.txt"}
            return httpx.Response(200, json=_file("file", name="renamed.txt"))
        if method == "DELETE" and path == f"{_FILES}/file":
            return httpx.Response(204)
        return httpx.Response(200, json={})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        driver = DataDriver(GoogleDriveProvider(Settings(), http))
        folder = driver.create_folder("KG", folder_id="parent")
        assert folder.is_folder and folder.name == "KG"
        assert driver.rename("file", "renamed.txt").name == "renamed.txt"
        assert driver.move("file", "dest").id == "file"
        assert driver.delete("file").id == "file"
