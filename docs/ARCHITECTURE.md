# py-data-driver — Architecture

## Overview

py-data-driver is a **provider-neutral** SDK for cloud data files. It uploads,
lists, searches, describes, and downloads files, and it exposes the exact same
operations from four callers — Python, the command line (`pdd`), an MCP host
(`pdd-mcp`), and FastAPI (`pdd serve`). It also creates folders and renames,
moves, or deletes files and folders. The first storage adapter is Google
Drive. An optional UTF-8 JSON object can describe each file with fields such as
source, format, provenance, or tags.

The design has two small seams that keep the system portable:

- **`StorageProvider`** — a protocol (duck-typed) implemented by each storage
  adapter. Only `GoogleDriveProvider` exists today; another backend (e.g.
  Dropbox) implements the same shape and is wired in the factory.
- **`DataDriver`** — the transport-agnostic service layer. Every caller (CLI,
  MCP, FastAPI, Python) talks to this one object, so a new provider requires no
  CLI, MCP, or HTTP changes.

```
            Python            CLI (`pdd`)         MCP (`pdd-mcp`)       FastAPI (`pdd serve`)
               │                   │                    │                      │
               └───────────────────┼────────────────────┼──────────────────────┘
                                   ▼
                       DataDriver  (service layer)          ← transport-agnostic
                         validation · local file handling · shared models/errors
                                   │
                         StorageProvider (protocol)          ← adapter seam
                                   │
                        GoogleDriveProvider                 ← Drive v3 REST adapter
                         OAuth refresh · upload/download · metadata sidecar
```

## Data pipeline (provider-neutral layers)

```
caller input (bytes stream / path / query / id)
   │  pdd.service          DataDriver: validate + normalize + local file handling
   ▼
StorageProvider call       upload / list_files / search_files / describe / download
   │  pdd.providers.google_drive   Drive v3 REST + OAuth + sidecar link
   ▼
FileInfo / FileDetails / FilePage (pydantic models)          ← shared result types
```

The models (`FileInfo`, `FileDetails`, `FilePage`, and the `PddError` hierarchy)
are the only shapes that cross the seam. `DataDriver` returns these from every
operation, and each transport serializes them (JSON for CLI, Pydantic for
Python, Pydantic/JSON for MCP, JSON responses for FastAPI).

## Module boundaries

### `pdd.models` — shared types and error taxonomy

- `FileInfo` (id, name, mime_type, size_bytes, modified_at, has_metadata,
  is_folder), `FileDetails` (adds `metadata`), `FilePage` (items +
  `next_page_token`).
- `PddError` with a `code` class attribute, and categorized subclasses:
  `InvalidInput`, `TooLarge`, `NotFound`, `Conflict`, `AuthRequired`,
  `PermissionDenied`, `UnsupportedFile`, `ProviderError`, `ConfigurationError`.
  Transport status mapping (HTTP status, CLI exit codes) derives from these
  codes so behavior stays consistent across callers.

### `pdd.provider` — the adapter contract

- `StorageProvider` — a `Protocol` declaring `close`, `upload`, `list_files`,
  `search_files`, `describe`, `download`. It is structural (no base class), so
  any object with the right methods is a provider.

### `pdd.service` — transport-agnostic operations

- `DataDriver(provider, settings)` — owns the provider, closes it on context
  exit, and adds validation and local file handling that no adapter should
  repeat.
- Validation: name sanitization (no path/control characters), upload size
  cap, `page_size` bounds, non-empty search query, non-empty file ID.
- Metadata: `parse_metadata` / `metadata_bytes` validate and canonicalize the
  UTF-8 JSON object (rejects non-dict, non-JSON numbers, invalid Unicode, and
  oversized payloads).
- Local files: `upload_path` / `download_path` read/write paths and publish
  downloads atomically (temporary file + hard link, or replace on overwrite).
- Folder/file management: `create_folder`, `rename`, `move`, and `delete`
  validate their names and IDs, then delegate to the provider.

### `pdd.config` — settings

- `Settings` (Pydantic) — provider selection, Google credentials/token, folder
  and shared-drive IDs, timeouts, size limits, MCP stage, HTTP token. Extra
  fields are forbidden; secrets are validated as non-whitespace.
- `load_settings` — merges a JSON file with `PDD_*` environment variables (env
  wins), resolves path fields relative to the config file, and maps failures to
  `ConfigurationError`.

### `pdd.factory` — provider selection

- `create_driver(settings=None)` — builds `GoogleDriveProvider` and returns a
  `DataDriver`. This is the single place a provider is chosen; a second backend
  adds a branch here only.

### `pdd.providers.google_drive` — the Drive adapter

- `DriveAuth` — an `httpx.Auth` that reuses an explicit access token or
  refreshes a gcloud `authorized_user` credential against the fixed Google
  token endpoint, caching the token with a 60-second safety margin.
- `GoogleDriveProvider` — maps the operations onto the Drive v3 REST API,
  filters the metadata sidecars from listings, and translates HTTP statuses into
  the shared error taxonomy. Files ≤ 5 MiB use multipart upload; larger files
  use a resumable session with 8 MiB chunks and server-offset probing after
  failures. `create_folder` / `rename` / `move` / `delete` map onto
  `POST /files`, `PATCH /files/{id}`, and `DELETE /files/{id}`.

### `pdd.cli`, `pdd.mcp_server`, `pdd.api` — the four transports

- `pdd.cli` — argparse entry point; prints the result as JSON on stdout and
  structured `{error: {code, message}}` on stderr with exit status 1.
- `pdd.mcp_server` — `FastMCP` server exposing `list_files`, `search_files`,
  `describe_file`, `upload_file`, `download_file`; file transfers are confined
  to the configured staging directory.
- `pdd.api` — `FastAPI` app (`create_app`) with `/health`, `/v1/files` (upload +
  list/search), `/v1/files/{id}` (describe), `/v1/files/{id}/content`
  (download), an optional bearer token, and a `PddError` handler mapping codes
  to HTTP statuses.
- `pdd` (`__init__`) — re-exports the public API (`DataDriver`, models,
  `create_driver`, `load_settings`).

## Data flow (upload with metadata)

```
caller.upload_path(data, metadata.json)
   │  DataDriver validates name/size, reads + canonicalizes metadata JSON
   ▼
provider.upload(stream, name, mime_type, metadata_json)
   │  GoogleDriveProvider: upload sidecar (.pdd-<uuid>.json, appProperty pdd_kind=metadata)
   │  then upload the data file with appProperty pdd_metadata = <sidecar id>
   ▼
FileDetails { id, ..., metadata }
```

The metadata sidecar is a separate Drive file in the same folder, linked from
the data file by ID in private `appProperties`. Listings filter sidecars out via
`not appProperties has { key='pdd_kind' and value='metadata' }`. `describe`
follows the link back and re-parses the sidecar into `FileDetails.metadata`.

## Data flow (download, atomic local publish)

```
download_path(id, destination)
   │  DataDriver: refuse existing destination unless overwrite
   ▼
provider.download(id, temp file) → writes bytes to a NamedTemporaryFile
   ▼
atomic publish: os.link(temp, destination)  (or temp.replace(destination) on overwrite)
   ▼
FileInfo
```

The temporary file sits in the destination directory so the hard link is cheap;
a failed download leaves the destination untouched and cleans up the temp file.
The FastAPI route instead spools downloads to a temporary file so a provider
failure can return a structured error rather than a truncated stream.

## Extension points

- **New storage provider:** implement the `StorageProvider` methods in
  `src/pdd/providers/<name>.py`, add its configuration fields and a branch in
  `pdd.factory.create_driver`. No CLI, MCP, or HTTP changes are needed for a
  provider that implements the same contract.
- **New transport:** construct a `DataDriver` (or call `create_driver`) and map
  its results to the new caller's output format; reuse the `PddError` codes for
  failure semantics.
- **New metadata representation:** the adapter chooses how to store/link JSON,
  as long as `upload` returns it and `describe` re-reads it as `metadata`.

## Constraints

- **Provider IDs and page tokens are opaque** — never parse or reconstruct
  them; pass them through verbatim.
- **Metadata is a UTF-8 JSON object** — an array, scalar, non-JSON number
  (`NaN`/`Infinity`), or lone surrogate is rejected; size is bounded
  (`max_metadata_bytes`, default 64 KiB, cap 1 MiB).
- **Uploads are size-bounded** (`max_upload_bytes`, default 1 GiB) and validated
  before any provider call.
- **MCP transfers are sandboxed** — absolute paths and paths resolving outside
  `PDD_MCP_STAGE` are rejected.
- **Secrets stay out of the tree** — OAuth client secrets and authorized-user
  JSON are supplied via configuration and environment variables, never checked
  in.
- **Native Google files are not binary-downloadable** — `download` rejects
  `application/vnd.google-apps.*`; export in Drive first.
