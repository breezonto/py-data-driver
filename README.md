# py-data-driver

Upload, list, search, describe, and download cloud data files from Python, the command line, an MCP host, or FastAPI. Create folders, and rename, move, or delete files and folders. The first provider is Google Drive. An optional UTF-8 JSON object can describe each file with fields such as source, format, provenance, or tags.

For a first upload and examples for each interface, see the [user guide](docs/user-guide.md).

## Quick start

Install Python 3.11+ and [uv](https://docs.astral.sh/uv/), then run these commands from this project directory.

```bash
uv sync
uv run pdd --help
uv run pytest
```

### Authorize Google Drive

1. Enable the Google Drive API in a Google Cloud project. Configure its OAuth consent screen and add your account as a test user if the app is in testing.
2. Create a **Desktop app** OAuth client and download its client configuration as `credentials.json`.
3. With the Google Cloud CLI installed, sign in and point PDD at the resulting authorized-user JSON. The command below uses a separate Cloud CLI configuration directory. If the login command prints a different credentials path, use that path.

```bash
CLOUDSDK_CONFIG="$HOME/.config/gcloud-pdd" gcloud auth application-default login \
  --client-id-file=credentials.json \
  --scopes=https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/drive.file
export PDD_GOOGLE_CREDENTIALS="$HOME/.config/gcloud-pdd/application_default_credentials.json"
uv run pdd list
```

The `drive.file` scope covers files created by or explicitly opened with the OAuth app. A new app can therefore have an empty listing even when your Drive contains files. For an app that must access arbitrary existing Drive files or folders, authorize the restricted `https://www.googleapis.com/auth/drive` scope if your account and organization allow it. Use the same OAuth app to see existing PDD metadata links. For a short session, you can supply an already authorized access token in `PDD_GOOGLE_ACCESS_TOKEN`.

[Google Cloud CLI login](https://docs.cloud.google.com/sdk/gcloud/reference/auth/application-default/login) · [Drive authorization scopes](https://developers.google.com/workspace/drive/api/guides/api-specific-auth)

## Command line

```bash
printf 'name,value\nMadrid,42\n' > dataset.csv
printf '{"source":"example","format":"csv","tags":["demo"]}\n' > dataset.metadata.json

uv run pdd upload dataset.csv --metadata dataset.metadata.json
uv run pdd list --page-size 20
uv run pdd ls 'FOLDER_ID'
uv run pdd search 'dataset'
uv run pdd search 'dataset.csv' --exact
uv run pdd list --page-token 'NEXT_PAGE_TOKEN'
uv run pdd describe 'FILE_ID'
uv run pdd download 'FILE_ID' downloaded.csv
uv run pdd mkdir 'New Folder'
uv run pdd mkdir 'New Folder' 'PARENT_FOLDER_ID'
uv run pdd rename 'FILE_ID' renamed.csv
uv run pdd move 'FILE_ID' 'FOLDER_ID'
uv run pdd delete 'FILE_ID'  # alias: rm
```

Use the `id` returned by upload or list. A download refuses to overwrite an existing destination unless you pass `--overwrite`. `rename`, `move`, and `delete` work on both files and folders; `delete` permanently removes the item. Successful commands return JSON on stdout. Operation errors return JSON on stderr and exit with status 1.

## FastAPI

```bash
uv run pdd serve
```

Open [Swagger UI](http://127.0.0.1:8000/docs). The server binds to loopback by default. If `PDD_HTTP_TOKEN` is set, use Swagger's **Authorize** button or send `Authorization: Bearer <token>` on every file request. That token controls access to the HTTP server. The server uses its configured Google identity for storage.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Check whether the app is running |
| POST | `/v1/files` | Upload a multipart `file` and optional `metadata_file` or `metadata` JSON text |
| GET | `/v1/files` | List child files and folders, or search files by `query`. Supports `folder_id`, `exact`, `page_size`, and `page_token` |
| GET | `/v1/files/{file_id}` | Read file information and attached JSON |
| GET | `/v1/files/{file_id}/content` | Download the original bytes |
| POST | `/v1/folders` | Create a subfolder (`name`, optional `folder_id`) |
| PATCH | `/v1/files/{file_id}` | Rename a file or folder (`name`) |
| POST | `/v1/files/{file_id}/move` | Move a file or folder into another folder (`folder_id`) |
| DELETE | `/v1/files/{file_id}` | Permanently delete a file or folder |

```bash
curl -fsS -F 'file=@dataset.csv' -F 'metadata_file=@dataset.metadata.json' \
  http://127.0.0.1:8000/v1/files
curl -fsS 'http://127.0.0.1:8000/v1/files/FILE_ID'
curl -fsS 'http://127.0.0.1:8000/v1/files/FILE_ID/content' -o downloaded.csv
```

## MCP over stdio

Create a staging directory and place any data and JSON files the agent needs inside it. Configure your MCP host with absolute paths so the host can start the server from its own working directory.

```json
{
  "mcpServers": {
    "py-data-driver": {
      "command": "/absolute/path/to/uv",
      "args": ["--directory", "/absolute/path/to/py-data-driver", "run", "pdd-mcp"],
      "env": {
        "PDD_GOOGLE_CREDENTIALS": "/absolute/path/to/application_default_credentials.json",
        "PDD_MCP_STAGE": "/absolute/path/to/stage"
      }
    }
  }
}
```

| Tool | Arguments |
| --- | --- |
| `list_files` | Optional `folder_id`, `page_size`, and `page_token` |
| `search_files` | Filename prefix `query`, optional `exact`, `folder_id`, `page_size`, and `page_token` |
| `describe_file` | `file_id` |
| `upload_file` | Stage-relative `path` and optional stage-relative `metadata_path` |
| `download_file` | `file_id`, stage-relative `destination`, optional `overwrite` |
| `create_folder` | `name`, optional `folder_id` |
| `rename` | `file_id`, `name` |
| `move` | `file_id`, `folder_id` |
| `delete` | `file_id` |

Keep the stage limited to files you want the agent to read or write. The MCP server rejects absolute paths and paths or symlinks that resolve outside the stage. Downloads require an existing destination directory.

## Configuration

Copy [pdd.example.json](pdd.example.json) to `pdd.json` or set the corresponding environment variables. CLI `--config PATH` takes precedence over `PDD_CONFIG` when choosing the config file. Otherwise, PDD looks for `pdd.json` in the working directory. Environment variables override JSON fields. Paths from JSON are relative to the config file. Relative paths from environment variables are relative to the process working directory.

| JSON field | Environment variable | Default and behavior |
| --- | --- | --- |
| `provider` | `PDD_PROVIDER` | `google_drive` |
| `google_credentials` | `PDD_GOOGLE_CREDENTIALS` | Optional authorized-user credentials file |
| `google_access_token` | `PDD_GOOGLE_ACCESS_TOKEN` | Optional short-lived token, preferred over the credentials file |
| `google_folder_id` | `PDD_GOOGLE_FOLDER_ID` | Optional upload destination and default folder filter. Otherwise upload and list at the My Drive root and search across accessible My Drive files |
| `google_shared_drive_id` | `PDD_GOOGLE_SHARED_DRIVE_ID` | Optional Shared Drive used when listing. Requires a folder ID, which can be the Shared Drive root ID |
| `google_timeout_seconds` | `PDD_GOOGLE_TIMEOUT_SECONDS` | 60 per network operation |
| `max_upload_bytes` | `PDD_MAX_UPLOAD_BYTES` | 1 GiB |
| `max_metadata_bytes` | `PDD_MAX_METADATA_BYTES` | 64 KiB, configurable up to 1 MiB |
| `mcp_stage` | `PDD_MCP_STAGE` | Optional staging directory. Configure it to enable MCP file transfers |
| `http_token` | `PDD_HTTP_TOKEN` | Optional HTTP bearer token. Required by `pdd serve` for a non-loopback bind |

A folder ID affects upload placement and listing. Calls by file ID use the Google identity's effective access. Prefer environment variables for tokens and keep credential JSON outside the project.

## Python

```python
from pathlib import Path

from pdd import create_driver

with create_driver() as driver:
    uploaded = driver.upload_path(Path("dataset.csv"), Path("dataset.metadata.json"))
    folder = driver.create_folder("Processed")
    driver.move(uploaded.id, folder.id)
    print(driver.describe(driver.rename(uploaded.id, "renamed.csv").id).metadata)
    driver.download_path(uploaded.id, Path("downloaded.csv"))
    driver.delete(folder.id)
```

For the provider contract and testing, see the [Development guide](docs/DEVELOPMENT.md); for the design and module boundaries, see [Architecture](docs/ARCHITECTURE.md); for the feature change log, see [docs/requirements](docs/requirements/REQ-0.md).
