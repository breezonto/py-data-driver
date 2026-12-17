"""Google Drive v3 REST adapter for binary data and linked JSON metadata."""

import io
import json
import re
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

import httpx
from pydantic import ValidationError

from ..config import Settings
from ..models import (
    AuthRequired,
    ConfigurationError,
    FileDetails,
    FileInfo,
    FilePage,
    InvalidInput,
    NotFound,
    PermissionDenied,
    ProviderError,
    TooLarge,
    UnsupportedFile,
)
from ..service import parse_metadata

_API = "https://www.googleapis.com/drive/v3/files"
_UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
_FIELDS = "id,name,mimeType,size,modifiedTime,appProperties,trashed,parents"
_SIDE_CAR = "pdd_metadata"
_KIND = "pdd_kind"
_FOLDER_MIME = "application/vnd.google-apps.folder"
_CHUNK = 8 * 1024**2
_MULTIPART_LIMIT = 5 * 1024**2


class DriveAuth(httpx.Auth):
    """Reuse an explicit access token or refresh a gcloud authorized-user credential."""

    def __init__(self, settings: Settings):
        self._settings = settings
        self._lock = threading.Lock()
        token = settings.google_access_token
        self._token = token.get_secret_value() if token else None
        self._expires = float("inf") if token else 0.0

    def sync_auth_flow(self, request: httpx.Request) -> Iterator[httpx.Request]:
        with self._lock:
            if time.monotonic() >= self._expires:
                self._refresh()
            request.headers["Authorization"] = f"Bearer {self._token}"
        yield request

    def _refresh(self) -> None:
        path = self._settings.google_credentials
        if path is None:
            raise AuthRequired("Set PDD_GOOGLE_CREDENTIALS or PDD_GOOGLE_ACCESS_TOKEN.")
        data = self._read_credentials(path)
        try:
            response = httpx.post(
                "https://oauth2.googleapis.com/token",
                data={"grant_type": "refresh_token", **data},
                timeout=self._settings.google_timeout_seconds,
            )
        except httpx.RequestError as exc:
            raise ProviderError("Could not reach Google's OAuth token endpoint.") from exc
        if response.status_code in {400, 401, 403}:
            raise AuthRequired("Google rejected the credential. Run the OAuth login again.")
        _check_response(response)
        try:
            token = response.json()
            access_token = token["access_token"]
            if not isinstance(access_token, str) or not access_token:
                raise ValueError("invalid access token")
            expires_in = int(token["expires_in"])
            self._token = access_token
            self._expires = time.monotonic() + max(0, expires_in - 60)
        except (ValueError, KeyError, TypeError) as exc:
            raise ProviderError("Google returned an invalid OAuth token response.") from exc

    @staticmethod
    def _read_credentials(path: Path) -> dict[str, str]:
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(document, dict) or document.get("type") != "authorized_user":
                raise ValueError("expected authorized_user credentials")
            fields = {
                name: document[name] for name in ("client_id", "client_secret", "refresh_token")
            }
            if not all(isinstance(value, str) and value for value in fields.values()):
                raise ValueError("invalid credential field")
            return fields
        except (OSError, ValueError, KeyError) as exc:
            raise ConfigurationError("Could not read Google authorized-user credentials.") from exc


def _check_response(response: httpx.Response) -> None:
    status = response.status_code
    if response.is_success:
        return
    if status == 401:
        raise AuthRequired("Google rejected the access token. Refresh it or sign in again.")
    if status == 403:
        try:
            reasons = {entry.get("reason") for entry in response.json()["error"]["errors"]}
        except (KeyError, TypeError, ValueError, AttributeError):
            reasons = set()
        if reasons & {"rateLimitExceeded", "userRateLimitExceeded"}:
            raise ProviderError("Google Drive rate limit exceeded.")
        raise PermissionDenied(
            "Google Drive denied access. Check OAuth scopes and Drive permissions."
        )
    if status == 404:
        raise NotFound("The Google Drive file or folder is missing or inaccessible.")
    if status == 400:
        raise InvalidInput(
            "Google Drive rejected the request. Check the file or folder ID and page token."
        )
    raise ProviderError(f"Google Drive returned HTTP {status}.")


def _json_object(response: httpx.Response) -> dict:
    try:
        body = response.json()
        if not isinstance(body, dict):
            raise ValueError("expected an object")
        return body
    except ValueError as exc:
        raise ProviderError("Google Drive returned an invalid response.") from exc


def _file_url(file_id: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", file_id):
        raise InvalidInput("The Google Drive file ID is invalid.")
    return f"{_API}/{file_id}"


def _query_literal(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace("'", "\\'")
    return f"'{escaped}'"


def _validate_folder_id(folder_id: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", folder_id):
        raise InvalidInput("Provide a Google Drive folder ID, without the URL or query parameters.")


class GoogleDriveProvider:
    def __init__(self, settings: Settings, client: httpx.Client | None = None):
        self.settings = settings
        self._client = (
            client
            if client is not None
            else httpx.Client(auth=DriveAuth(settings), timeout=settings.google_timeout_seconds)
        )

    def close(self) -> None:
        self._client.close()

    def _request(
        self, method: str, url: str | httpx.URL, *, check: bool = True, **kwargs
    ) -> httpx.Response:
        try:
            response = self._client.request(method, url, **kwargs)
        except httpx.RequestError as exc:
            raise ProviderError("Could not complete the Google Drive request.") from exc
        if check:
            _check_response(response)
        return response

    def _get_file(self, file_id: str) -> dict:
        item = _json_object(
            self._request(
                "GET", _file_url(file_id), params={"fields": _FIELDS, "supportsAllDrives": "true"}
            )
        )
        if item.get("trashed") or item.get("appProperties", {}).get(_KIND) == "metadata":
            raise NotFound("The data file is missing.")
        return item

    @staticmethod
    def _info(item: dict) -> FileInfo:
        try:
            return FileInfo(
                id=item["id"],
                name=item["name"],
                mime_type=item["mimeType"],
                size_bytes=item.get("size"),
                modified_at=item.get("modifiedTime"),
                has_metadata=_SIDE_CAR in item.get("appProperties", {}),
                is_folder=item["mimeType"] == _FOLDER_MIME,
            )
        except (KeyError, ValidationError, TypeError) as exc:
            raise ProviderError("Google Drive returned invalid file information.") from exc

    def list_files(
        self, *, folder_id: str | None, page_size: int, page_token: str | None
    ) -> FilePage:
        folder = folder_id if folder_id is not None else self.settings.google_folder_id or "root"
        return self._list_page(folder_id=folder, page_size=page_size, page_token=page_token)

    def search_files(
        self,
        query: str,
        *,
        exact: bool,
        folder_id: str | None,
        page_size: int,
        page_token: str | None,
    ) -> FilePage:
        operator = "=" if exact else "contains"
        return self._list_page(
            folder_id=folder_id if folder_id is not None else self.settings.google_folder_id,
            page_size=page_size,
            page_token=page_token,
            name_filter=f"name {operator} {_query_literal(query)}",
        )

    def _list_page(
        self,
        *,
        folder_id: str | None,
        page_size: int,
        page_token: str | None,
        name_filter: str | None = None,
    ) -> FilePage:
        clauses = [
            "trashed = false",
            f"not appProperties has {{ key='{_KIND}' and value='metadata' }}",
        ]
        if folder_id is not None:
            _validate_folder_id(folder_id)
            clauses.append(f"{_query_literal(folder_id)} in parents")
        params = {
            "fields": f"nextPageToken,incompleteSearch,files({_FIELDS})",
            "pageSize": str(page_size),
            "supportsAllDrives": "true",
        }
        if name_filter is not None:
            clauses.extend((f"mimeType != '{_FOLDER_MIME}'", name_filter))
        else:
            params["orderBy"] = "name"
        params["q"] = " and ".join(clauses)
        if page_token:
            params["pageToken"] = page_token
        if drive := self.settings.google_shared_drive_id:
            params.update(corpora="drive", driveId=drive, includeItemsFromAllDrives="true")
        listing = _json_object(self._request("GET", _API, params=params))
        if listing.get("incompleteSearch"):
            raise ProviderError("Google Drive could not complete the file search.")
        return FilePage(
            items=[self._info(item) for item in listing.get("files", [])],
            next_page_token=listing.get("nextPageToken"),
        )

    def _read_media(self, file_id: str, target: BinaryIO, limit: int | None = None) -> None:
        params = {"alt": "media", "supportsAllDrives": "true"}
        try:
            with self._client.stream("GET", _file_url(file_id), params=params) as response:
                if response.is_error:
                    response.read()
                _check_response(response)
                size = 0
                for chunk in response.iter_bytes(chunk_size=256 * 1024):
                    size += len(chunk)
                    if limit is not None and size > limit:
                        raise TooLarge(f"JSON metadata exceeds {limit} bytes.")
                    target.write(chunk)
        except httpx.RequestError as exc:
            raise ProviderError("Could not finish downloading from Google Drive.") from exc

    def describe(self, file_id: str) -> FileDetails:
        item = self._get_file(file_id)
        metadata = None
        if sidecar := item.get("appProperties", {}).get(_SIDE_CAR):
            buffer = io.BytesIO()
            limit = self.settings.max_metadata_bytes
            try:
                self._read_media(sidecar, buffer, limit=limit)
                metadata = parse_metadata(buffer.getvalue(), limit)
            except (InvalidInput, NotFound, TooLarge) as exc:
                raise ProviderError(
                    "The linked Google Drive metadata is missing or invalid."
                ) from exc
        return FileDetails(**self._info(item).model_dump(), metadata=metadata)

    def download(self, file_id: str, target: BinaryIO) -> FileInfo:
        info = self._info(self._get_file(file_id))
        if info.mime_type.startswith("application/vnd.google-apps."):
            raise UnsupportedFile(
                "Download requires a binary Drive file. Export native Google files in Drive."
            )
        self._read_media(file_id, target)
        return info

    def create_folder(self, name: str, *, folder_id: str | None) -> FileDetails:
        body: dict[str, object] = {"name": name, "mimeType": _FOLDER_MIME}
        if folder_id is not None:
            _validate_folder_id(folder_id)
            body["parents"] = [folder_id]
        params = {"fields": _FIELDS, "supportsAllDrives": "true"}
        item = _json_object(self._request("POST", _API, params=params, json=body))
        return FileDetails(**self._info(item).model_dump())

    def rename(self, file_id: str, name: str) -> FileDetails:
        self._get_file(file_id)
        item = _json_object(
            self._request(
                "PATCH",
                _file_url(file_id),
                params={"fields": _FIELDS, "supportsAllDrives": "true"},
                json={"name": name},
            )
        )
        return FileDetails(**self._info(item).model_dump())

    def move(self, file_id: str, folder_id: str) -> FileDetails:
        _validate_folder_id(folder_id)
        current = self._get_file(file_id)
        params: dict[str, str] = {
            "fields": _FIELDS,
            "supportsAllDrives": "true",
            "addParents": folder_id,
        }
        if parents := current.get("parents"):
            params["removeParents"] = ",".join(parents)
        item = _json_object(self._request("PATCH", _file_url(file_id), params=params, json={}))
        return FileDetails(**self._info(item).model_dump())

    def delete(self, file_id: str) -> FileInfo:
        info = self._info(self._get_file(file_id))
        self._request("DELETE", _file_url(file_id), params={"supportsAllDrives": "true"})
        return info

    def upload(
        self, source: BinaryIO, *, name: str, mime_type: str, metadata_json: bytes | None
    ) -> FileDetails:
        if not re.fullmatch(r"[a-zA-Z0-9!#$&^_.+-]+/[a-zA-Z0-9!#$&^_.+-]+", mime_type):
            raise InvalidInput("Provide a MIME type without parameters.")
        if mime_type.lower().startswith("application/vnd.google-apps."):
            raise UnsupportedFile("Upload requires a binary file MIME type.")
        metadata = None
        properties = {}
        if metadata_json is not None:
            metadata = parse_metadata(metadata_json, self.settings.max_metadata_bytes)
            sidecar = self._create(
                io.BytesIO(metadata_json),
                f".pdd-{uuid4().hex}.json",
                "application/json",
                {_KIND: "metadata"},
            )
            properties[_SIDE_CAR] = sidecar["id"]
        # The data file and its pointer become visible together. If this request
        # fails ambiguously, keep the sidecar in case the data file was committed.
        data = self._create(source, name, mime_type, properties)
        return FileDetails(**self._info(data).model_dump(), metadata=metadata)

    def _create(
        self, source: BinaryIO, name: str, mime_type: str, properties: dict[str, str]
    ) -> dict:
        body = {"name": name, "mimeType": mime_type, "appProperties": properties}
        if folder := self.settings.google_folder_id:
            body["parents"] = [folder]
        source.seek(0, io.SEEK_END)
        size = source.tell()
        source.seek(0)
        params = {"fields": _FIELDS, "supportsAllDrives": "true"}
        if size <= _MULTIPART_LIMIT:
            boundary = uuid4().hex
            content = (
                f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode()
                + json.dumps(body).encode()
                + f"\r\n--{boundary}\r\nContent-Type: {mime_type}\r\n\r\n".encode()
                + source.read()
                + f"\r\n--{boundary}--\r\n".encode()
            )
            return _json_object(
                self._request(
                    "POST",
                    _UPLOAD,
                    params={**params, "uploadType": "multipart"},
                    headers={"Content-Type": f"multipart/related; boundary={boundary}"},
                    content=content,
                )
            )
        response = self._request(
            "POST",
            _UPLOAD,
            params={**params, "uploadType": "resumable"},
            headers={"X-Upload-Content-Type": mime_type, "X-Upload-Content-Length": str(size)},
            json=body,
        )
        session = httpx.URL(response.headers.get("Location", ""))
        expected = httpx.URL(_UPLOAD)
        if (
            session.scheme != expected.scheme
            or session.netloc != expected.netloc
            or session.path != expected.path
            or session.userinfo
        ):
            raise ProviderError("Google returned an unexpected resumable upload URL.")
        return self._send_chunks(session, source, size)

    def _send_chunks(self, session: httpx.URL, source: BinaryIO, size: int) -> dict:
        offset = 0
        stalled = 0
        while offset < size:
            source.seek(offset)
            length = min(_CHUNK, size - offset)
            chunk = source.read(length)
            if len(chunk) != length:
                raise InvalidInput("The source file changed during upload.")
            headers = {"Content-Range": f"bytes {offset}-{offset + len(chunk) - 1}/{size}"}
            try:
                response = self._request(
                    "PUT", session, check=False, headers=headers, content=chunk
                )
            except ProviderError:
                response = self._probe(session, size)
            else:
                if response.status_code >= 500 or response.status_code == 429:
                    response = self._probe(session, size)
            if response.status_code != 308:
                _check_response(response)
                return _json_object(response)
            acknowledged = response.headers.get("Range")
            match = re.fullmatch(r"bytes=0-(\d+)", acknowledged or "")
            next_offset = int(match[1]) + 1 if match else 0
            if (acknowledged and not match) or not offset <= next_offset <= offset + len(chunk):
                raise ProviderError("Google Drive returned an invalid upload range.")
            stalled = stalled + 1 if next_offset == offset else 0
            if stalled >= 3:
                raise ProviderError("Google Drive upload stopped making progress.")
            offset = next_offset
        raise ProviderError("Google Drive did not confirm the completed upload.")

    def _probe(self, session: httpx.URL, size: int) -> httpx.Response:
        return self._request(
            "PUT",
            session,
            check=False,
            headers={"Content-Range": f"bytes */{size}"},
            content=b"",
        )
