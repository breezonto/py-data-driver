# REQ-4 — Four transports aligned through DataDriver

## Summary

Expose the same five operations from Python, the command line (`pdd`), an MCP
host (`pdd-mcp`), and FastAPI (`pdd serve`), all built on one `DataDriver`.

## Motivation

Different agents and scripts prefer different entry points, but the behavior
must stay identical. Routing every transport through `DataDriver` keeps
validation, error semantics, and serialization in one place.

## Acceptance criteria

- **Python** — `create_driver()` returns a `DataDriver` usable as a context
  manager with `upload_path`, `list_files`, `search_files`, `describe`,
  `download_path`. ✅
- **CLI** — `pdd` exposes `upload`, `list` (alias `ls`), `search`, `describe`,
  `download`, `mcp`, and `serve`; success prints JSON on stdout, errors print
  `{error: {code, message}}` on stderr and exit 1. ✅
- **MCP** — `pdd-mcp` registers `list_files`, `search_files`, `describe_file`,
  `upload_file`, and `download_file`, with file transfers confined to
  `PDD_MCP_STAGE`. ✅
- **FastAPI** — `pdd serve` exposes `/health`, `POST /v1/files`,
  `GET /v1/files`, `GET /v1/files/{id}`, and `GET /v1/files/{id}/content`, with
  an optional bearer token and `PddError` → HTTP status mapping. ✅
- A real stdio MCP handshake is exercised by a subprocess test. ✅

## Design notes / constraints

- The HTTP token (`PDD_HTTP_TOKEN`) is required to bind a non-loopback address.
- HTTP downloads spool to a temporary file so a provider failure returns a
  structured error rather than a truncated stream.
- MCP rejects absolute paths and paths resolving outside the stage; the
  destination's parent directory must exist.

## Status

done
