# REQ-5 — Configuration from JSON and environment variables

## Summary

Configure the driver from a JSON file and `PDD_*` environment variables with a
defined precedence, path resolution, and validation, keeping secrets out of the
tree.

## Motivation

The Google credentials, folder and shared-drive IDs, size limits, MCP stage,
and HTTP token all need to be configurable per machine and per deployment,
without hard-coding secrets or paths.

## Acceptance criteria

- `Settings` is a Pydantic model with `extra="forbid"`; `load_settings` merges
  `pdd.json` (or `--config`/`PDD_CONFIG`) with `PDD_*` environment variables,
  environment winning. ✅
- Path fields (`google_credentials`, `mcp_stage`) resolve relative to the config
  file; paths from environment variables resolve relative to the process
  working directory. ✅
- Secrets (`http_token`, `google_access_token`) must contain a non-whitespace
  value, and `google_shared_drive_id` requires `google_folder_id`. ✅
- Invalid or missing config raises `ConfigurationError` without leaking secret
  values into messages. ✅

## Design notes / constraints

- `max_upload_bytes` defaults to 1 GiB; `max_metadata_bytes` defaults to 64 KiB
  and caps at 1 MiB.
- Every `Settings` field maps to a `PDD_<UPPER>` variable in `load_settings`.
- `google_access_token` (a short-lived token) is preferred over the credentials
  file when both are present.

## Status

done
