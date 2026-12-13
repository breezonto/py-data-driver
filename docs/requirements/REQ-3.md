# REQ-3 — Optional UTF-8 JSON metadata attached to each file

## Summary

Let every operation attach or read an optional JSON object that describes a
file (source, format, provenance, tags, …), stored out-of-band and returned by
describe, with strict validation and a configurable size limit.

## Motivation

Cloud files often need context that their bytes do not carry. An out-of-band
JSON object keeps the data file untouched while giving callers a structured,
queryable description. Strict validation keeps corrupt or oversized metadata
from reaching storage.

## Acceptance criteria

- `upload` accepts `metadata` (a Python dict) or `upload_path` reads a JSON
  file, and `describe` returns it under `FileDetails.metadata`. ✅
- The metadata is validated as a UTF-8 JSON object: arrays, scalars, non-JSON
  numbers (`NaN`/`Infinity`), lone surrogates, and non-UTF-8 bytes are rejected
  with `InvalidInput`. ✅
- Size is bounded by `max_metadata_bytes` (default 64 KiB, cap 1 MiB); an
  oversized payload raises `TooLarge`. ✅
- `FileInfo.has_metadata` advertises the link without fetching the JSON, and
  `describe` returns `null` when no metadata is attached (an empty object stays
  `{}`). ✅
- On Google Drive the metadata is a separate `.pdd-*.json` sidecar linked by
  ID in private `appProperties`, filtered from listings. ✅

## Design notes / constraints

- `parse_metadata` and `metadata_bytes` canonicalize the object
  (`ensure_ascii=False`, `allow_nan=False`, no whitespace) so validation is
  shared across the CLI, MCP, FastAPI, and Python callers.
- The sidecar inherits the folder's Drive permissions; keep both objects when
  moving or sharing data so the metadata remains accessible.
- A file from another application can be described with `metadata: null` when
  PDD has no link.

## Status

done
