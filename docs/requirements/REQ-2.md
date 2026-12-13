# REQ-2 — Google Drive adapter (OAuth, upload, and metadata link)

## Summary

Implement `GoogleDriveProvider` as the first `StorageProvider`: a Google Drive
v3 REST adapter that refreshes a gcloud authorized-user credential, uploads
binary files via multipart or resumable sessions, lists/searches/describes/
downloads, and links the JSON metadata sidecar.

## Motivation

Google Drive is the reference backend. It must demonstrate the full provider
contract — byte transfer, paging, folder browsing, filename search, and the
metadata sidecar — and map Drive's HTTP statuses onto the shared error taxonomy
so every transport reports failures consistently.

## Acceptance criteria

- `DriveAuth` reuses an explicit access token or refreshes an
  `authorized_user` credential against the fixed Google token endpoint, caching
  the token with a 60-second safety margin. ✅
- `upload` reads a seekable stream; files ≤ 5 MiB use multipart upload, larger
  files use a resumable session with 8 MiB chunks and server-offset probing
  after a 5xx/429/interrupted chunk. ✅
- `list_files` / `search_files` return paged `FilePage`s, set `is_folder`, filter
  the metadata sidecars, and honor the configured folder and shared drive. ✅
- `describe` follows the sidecar link and re-parses it into
  `FileDetails.metadata`. ✅
- `download` streams original bytes and rejects `application/vnd.google-apps.*`
  with `UnsupportedFile`. ✅
- HTTP statuses map to the shared errors (401 → `AuthRequired`,
  403 → `PermissionDenied`/rate-limit, 404 → `NotFound`, 400 → `InvalidInput`,
  others → `ProviderError`). ✅
- The resumable upload session URL is validated against the expected Google
  endpoint before any file bytes or token are sent. ✅

## Design notes / constraints

- The metadata sidecar is a separate `.pdd-<uuid>.json` Drive file in the same
  folder, linked from the data file by ID in private `appProperties`
  (`pdd_metadata` → sidecar id, `pdd_kind=metadata` marks the sidecar).
- Listings filter sidecars with
  `not appProperties has { key='pdd_kind' and value='metadata' }`.
- Uploads always create a new file; there is no joint transaction for the
  sidecar and data file, so an ambiguous failure can leave an orphan sidecar.

## Status

done
