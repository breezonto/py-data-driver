# REQ-0 — Baseline requirements (py-data-driver)

> This is the baseline requirements document. New requirements are added as
> `REQ-1.md`, `REQ-2.md`, … in this folder, one file per requirement/feature,
> edited by hand as the project evolves. `REQ-N.md` files capture *proposals*.

## Functional requirements (current state)

| # | Requirement | Status |
|---|---|---|
| 1 | Upload, list, search, describe, and download cloud data files behind a provider-neutral interface. | ✅ |
| 2 | Ship a Google Drive adapter as the first `StorageProvider` implementation. | ✅ |
| 3 | Expose the same operations from Python, the command line (`pdd`), an MCP host (`pdd-mcp`), and FastAPI (`pdd serve`). | ✅ |
| 4 | Attach an optional UTF-8 JSON object (metadata) to each file, and return it through describe. | ✅ |
| 5 | Categorize failures with shared, provider-neutral error codes. | ✅ |
| 6 | Configure the driver from a JSON file and `PDD_*` environment variables. | ✅ |
| 7 | Create folders and rename, move, or delete files and folders. | ✅ |
| 8 | Docs in `docs/` plus this `requirements/` folder. | ✅ |

## Non-functional requirements

- **Provider-neutrality:** storage behavior sits behind the `StorageProvider`
  protocol and every caller shares one `DataDriver`, so a new provider needs no
  CLI, MCP, or HTTP changes.
- **No credentials in the tree:** OAuth client secrets and authorized-user JSON
  are supplied via configuration and environment variables, never committed.
- **Credential-free tests:** the suite runs against an in-memory provider and
  HTTPX's mock transport, so it needs no Google account.
- **Consistent failure semantics:** successful CLI commands print JSON on
  stdout; errors print `{error: {code, message}}` on stderr and exit 1. HTTP
  maps each `PddError` code to a stable status.

## Constraints

1. **Provider IDs and page tokens are opaque** — pass them through verbatim.
2. **Metadata is a UTF-8 JSON object** — bounded by `max_metadata_bytes`
   (default 64 KiB, cap 1 MiB); arrays, scalars, non-JSON numbers, and lone
   surrogates are rejected.
3. **Uploads are size-bounded** (`max_upload_bytes`, default 1 GiB) and
   validated before any provider call.
4. **MCP transfers are sandboxed** to `PDD_MCP_STAGE`; absolute paths and
   escaping paths are rejected.
5. **Native Google files are not binary-downloadable** — reject
   `application/vnd.google-apps.*`; export in Drive first.

## Roadmap

- A second storage adapter (e.g. Dropbox) to exercise the `StorageProvider`
  seam.
- A broader set of metadata actions (e.g. update/remove attached JSON).

## Convention for `REQ-N.md`

Each future requirement file should state, at minimum:

- **Summary** — one line.
- **Motivation** — why.
- **Acceptance criteria** — checkable outcomes.
- **Design notes / constraints** — anything provider/transport-specific.
- **Status** — proposed / in-progress / done / blocked.
