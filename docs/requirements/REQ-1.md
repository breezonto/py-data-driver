# REQ-1 — Provider-neutral architecture behind a portable interface

## Summary

Expose cloud data files through a `StorageProvider` protocol and a shared
`DataDriver` service, so storage backends and callers are decoupled and a new
backend can be added without touching the CLI, MCP, or HTTP layers.

## Motivation

The first backend is Google Drive, but the operations (upload, list, search,
describe, download) are generic. Locking the four transports to Drive would make
adding a second backend a cross-cutting change. A small protocol plus a single
service layer makes a new provider a one-file addition.

## Acceptance criteria

- `StorageProvider` is a structural `Protocol` declaring `close`, `upload`,
  `list_files`, `search_files`, `describe`, and `download`. ✅
- `DataDriver(provider, settings)` owns the provider, closes it on context exit,
  and adds validation and local file handling no adapter repeats. ✅
- Shared result types (`FileInfo`, `FileDetails`, `FilePage`) and a categorized
  `PddError` hierarchy (`InvalidInput`, `TooLarge`, `NotFound`, `Conflict`,
  `AuthRequired`, `PermissionDenied`, `UnsupportedFile`, `ProviderError`,
  `ConfigurationError`) cross the seam. ✅
- `create_driver` is the single provider-selection point. ✅
- The in-memory `MemoryProvider` fixture exercises the shared service and all
  four transports without a real backend. ✅

## Design notes / constraints

- The protocol is duck-typed (no base class), so any object with the right
  methods is a provider.
- Validation (filename sanitization, upload size cap, `page_size` bounds, search
  query, file ID) lives in `DataDriver`, not in each adapter.
- `download_path` publishes atomically: a temporary file in the destination
  directory is hard-linked (or replaced on overwrite), so a failed download
  leaves the destination untouched.

## Status

done
