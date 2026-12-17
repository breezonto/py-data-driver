# REQ-6 — Folder and file management (create, rename, move, delete)

## Summary

Add folder and file management to the provider contract and all four transports:
create a subfolder, and rename, move, or permanently delete files and folders.

## Motivation

The first release could upload, list, search, describe, and download, but could
not organize storage: there was no way to create a folder, rename an item, move
it between folders, or remove it. A data workflow needs these to stage and
reorganize files without leaving the SDK.

## Acceptance criteria

- `StorageProvider` gains `create_folder`, `rename`, `move`, and `delete`; the
  `DataDriver` exposes them with the same validation (name sanitization, opaque
  IDs). ✅
- `rename`, `move`, and `delete` accept any file or folder ID (Google Drive
  treats them uniformly). ✅
- `create_folder` creates a subfolder, optionally inside a parent folder. ✅
- `move` relocates an item into another folder, removing it from its current
  parent (the adapter reads `parents` to build `removeParents`). ✅
- `delete` permanently deletes (`DELETE /files/{id}`, not trash) and returns the
  deleted item's information. ✅
- All four are wired through the CLI (`mkdir`, `rename`, `move`, `delete`/`rm`),
  the MCP server (`create_folder`, `rename`, `move`, `delete`), FastAPI
  (`POST /v1/folders`, `PATCH /v1/files/{id}`, `POST /v1/files/{id}/move`,
  `DELETE /v1/files/{id}`), and Python. ✅
- Tests cover the in-memory provider and the Drive REST mapping. ✅

## Design notes / constraints

- `delete` is **permanent** (Drive `files.delete`), unlike Drive's trash. Callers
  should confirm before deleting.
- `move` fetches the current parent(s) first so it can remove them; a Drive file
  may have multiple parents.
- `rename`/`move`/`delete` refuse to act on the internal metadata sidecars and
  trashed items via the same `_get_file` guard used by `describe`/`download`.

## Status

done
