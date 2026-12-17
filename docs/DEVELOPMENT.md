# py-data-driver — Development Guide

## Requirements

- Python 3.11+.
- [uv](https://docs.astral.sh/uv/) for the lockfile and `uv run` commands.
- Google credentials only when exercising the real Drive adapter (see the
  [README](../README.md) OAuth setup); the test suite runs without them.

## File layout

| File | Purpose |
|---|---|
| `src/pdd/models.py` | Public result types (`FileInfo`, `FileDetails`, `FilePage`) and the categorized `PddError` hierarchy. |
| `src/pdd/provider.py` | `StorageProvider` protocol — the adapter contract. |
| `src/pdd/service.py` | `DataDriver` — shared validation, local file handling, and provider-independent methods. |
| `src/pdd/config.py` | `Settings` + `load_settings` (JSON file and `PDD_*` environment variables). |
| `src/pdd/factory.py` | `create_driver` — provider selection. |
| `src/pdd/providers/google_drive.py` | Google Drive v3 REST adapter: OAuth refresh, upload (multipart + resumable), metadata sidecar, byte transfer. |
| `src/pdd/cli.py` | `pdd` command-line entry point. |
| `src/pdd/mcp_server.py` | `pdd-mcp` stdio MCP server with the five tools. |
| `src/pdd/api.py` | `pdd serve` FastAPI application (`create_app`). |
| `src/pdd/__init__.py` | Public package exports. |
| `tests/` | `conftest.py` in-memory provider fixture, `test_interfaces.py` (service + transports), `test_google_drive.py` (mocked transport). |
| `docs/` | Architecture, this guide, and the `requirements/` change log. |

## Code map

| Module | Responsibility |
| --- | --- |
| `pdd.models` | Public result types and categorized errors |
| `pdd.provider` | `StorageProvider` protocol |
| `pdd.service` | Shared validation, local file handling, and provider-independent methods |
| `pdd.config` and `pdd.factory` | Settings and provider construction |
| `pdd.providers.google_drive` | Drive REST mapping, authorized-user token refresh, and byte transfer |
| `pdd.cli`, `pdd.mcp_server`, `pdd.api` | Adapters for each caller |

Put storage behavior behind the provider protocol and type transport results
using the shared models. Create a driver with `DataDriver(provider, settings)`
to inject an adapter in Python or a test. The context manager closes the
provider. FastAPI owns the driver created during its lifespan. An injected
FastAPI driver remains the caller's responsibility.

## Provider contract

| Operation | Contract |
| --- | --- |
| `upload` | Read a seekable binary stream from byte zero. Store original bytes, MIME type and name, plus optional compact UTF-8 JSON bytes. Return the resulting file information and metadata |
| `list_files` | Return one `FilePage` of immediate child files and folders. Set `is_folder` on folders and omit internal metadata objects. Accept an optional folder ID override |
| `search_files` | Return one `FilePage` of files matching the filename prefix or complete filename. Accept an optional folder ID filter and omit internal metadata objects |
| `describe` | Return `FileDetails` with metadata when present and `null` when absent. An empty metadata object stays `{}` |
| `download` | Write original bytes to the supplied stream and leave it open. Return `FileInfo`. A failure can leave partial bytes in caller-owned streams |
| `create_folder` | Create a subfolder, optionally inside a parent folder, and return its `FileDetails` (`is_folder` true, no metadata) |
| `rename` | Rename a file or folder and return its updated `FileDetails` |
| `move` | Move a file or folder into another folder (removing it from its current parent) and return its updated `FileDetails` |
| `delete` | Permanently delete a file or folder and return its former `FileInfo` |
| `close` | Release provider connections or other resources. A stateless adapter can implement this as a no-op |

Treat provider IDs and page tokens as opaque. List results advertise
`has_metadata` without fetching the JSON. Common error types include invalid
input, unauthorized credentials, permission denied, missing file, unsupported
file, size exceeded, and provider failure. Use the existing error types so
transport status mapping stays consistent.

To add Dropbox, implement the protocol in `src/pdd/providers/dropbox.py`. Add
its configuration and factory branch, then exercise the adapter with mocked
requests and the transport tests. The adapter can choose how to store or link
JSON. Preserve upload, listing, search, describe, download, folder creation,
rename, move, delete, and error semantics. No CLI, MCP, or HTTP changes are
needed for a provider that implements the same contract.

## Google Drive behavior

- Data files are ordinary binary Drive files. Folders, native Docs, Sheets,
  Slides, and shortcuts can appear in listings and expose information through
  describe. Use a folder ID to list its children. Use Drive export to obtain a
  binary copy of a native document.
- Attached JSON is stored as a separate `.pdd-*.json` Drive file in the same
  folder. It inherits the folder's Drive permissions. The data file links to the
  JSON by ID in private `appProperties`. PDD filters the sidecars from listings.
  Keep both objects when moving or sharing data so the metadata remains
  accessible. A file from another application can be downloaded by ID where the
  OAuth identity has access, with `metadata: null` when PDD has no link.
- The adapter uploads a sidecar before publishing its data file with the link.
  Drive has no joint transaction for those objects. If publishing fails or the
  caller loses the response, the sidecar can remain and a successfully committed
  file may still exist. Check the listing before retrying an ambiguous upload.
  Upload always creates a new file, even when a file with the same name already
  exists.
- Files up to 5 MiB use multipart upload. Larger files use a resumable session
  with 8 MiB chunks and server offsets. On an interrupted chunk or a server
  error the adapter queries the session offset before continuing. A process
  restart starts a new upload.
- CLI and MCP downloads stage bytes in a temporary file in the destination
  directory. A successful transfer publishes the result atomically, using a hard
  link with overwrite disabled or a replacement with overwrite enabled. The
  destination filesystem must support hard links for no-overwrite publication.
- FastAPI parses multipart requests into upload streams and applies the
  configured upload limit before Drive writes. Use ingress request-size limits
  and HTTPS if you deploy the app beyond local manual testing. HTTP downloads
  spool to a local temporary file before sending a response so that a provider
  failure can return a structured error. Disk space must accommodate active
  downloads.
- Folder and file management maps onto the Drive v3 REST verbs: `create_folder`
  is `POST /files` with the folder MIME type and optional parent; `rename` is
  `PATCH /files/{id}` with a new `name`; `move` is `PATCH /files/{id}` with
  `addParents` plus `removeParents` for the current parent; `delete` is
  `DELETE /files/{id}` (permanent, not trash). The adapter reads `parents` so
  `move` can remove the item from its current location.

[Drive upload protocol](https://developers.google.com/workspace/drive/api/guides/manage-uploads) · [Drive custom properties](https://developers.google.com/workspace/drive/api/guides/properties) · [Drive search syntax](https://developers.google.com/workspace/drive/api/guides/search-files)

## Testing

```bash
uv sync
uv run pytest
```

Tests use an in-memory provider (`tests/conftest.py`) for the shared service,
CLI, FastAPI, and MCP tools. Google Drive tests
(`tests/test_google_drive.py`) use HTTPX's mock transport and cover multipart,
metadata links, OAuth refresh, and resumable upload recovery. A subprocess test
performs a real stdio MCP handshake. These tests run without Google credentials.
To verify against a real account, follow the README's OAuth setup and run the
upload, list, describe, and download examples with a disposable file.

## Adding another provider

1. Implement the `StorageProvider` methods in
   `src/pdd/providers/<name>.py`.
2. Add any provider-specific fields to `Settings` (and `PDD_*` mapping in
   `load_settings`), plus a branch in `pdd.factory.create_driver`.
3. Exercise the adapter with mocked requests (as in
   `tests/test_google_drive.py`) and run the shared transport tests against the
   in-memory provider to confirm the contract.

## Verification

```bash
uv sync
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv build
```

## Coding rules

- Keep SDK and REST behavior inside provider modules. Keep CLI, MCP, and HTTP
  behavior aligned through `DataDriver`.
- Add provider tests with mocked transport and use the existing in-memory
  fixtures for shared or transport behavior.
- Keep OAuth client secrets and authorized-user JSON out of source control.
