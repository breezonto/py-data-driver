# py-data-driver user guide

Use `pdd` to upload a local file to Google Drive, attach optional JSON metadata, and retrieve the original file later. You can make the same calls from a terminal, Python, an HTTP client, or an MCP host. Every upload returns a Drive file `id`. Keep that ID for subsequent calls to describe or download the file, since multiple files can share a name.

## 1. Install and connect Google Drive

Install [uv](https://docs.astral.sh/uv/) and the [Google Cloud CLI](https://docs.cloud.google.com/sdk/docs/install). Use Python 3.11 or later. From the `py-data-driver` project directory, run:

```bash
uv sync
uv run pdd --help
```

In Google Cloud Console, enable the Google Drive API, configure the OAuth consent screen, and add your account to the test users if required. Create a **Desktop app** OAuth client and download its credentials as `credentials.json`. Then run:

```bash
CLOUDSDK_CONFIG="$HOME/.config/gcloud-pdd" gcloud auth application-default login \
  --client-id-file=credentials.json \
  --scopes=https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/drive.file

export PDD_GOOGLE_CREDENTIALS="$HOME/.config/gcloud-pdd/application_default_credentials.json"
uv run pdd list
```

This command uses a separate Google Cloud CLI configuration directory for `pdd`. Use the path printed by `gcloud` if it differs from the one above. The downloaded `credentials.json` identifies the OAuth app. The generated `application_default_credentials.json` authorizes `pdd` to use your Drive account. Keep both out of version control.

The command includes `cloud-platform` for the Google Cloud CLI login and `drive.file` for access to files created by or opened with the app. An initial empty list is normal. Accessing arbitrary files already in Drive may require authorization with the broader `https://www.googleapis.com/auth/drive` scope, if allowed by your account and organization. [Google Cloud CLI login](https://docs.cloud.google.com/sdk/gcloud/reference/auth/application-default/login) · [Drive authorization scopes](https://developers.google.com/workspace/drive/api/guides/api-specific-auth)

### Access existing Drive files

In the same Cloud project, go to **Google Auth Platform → Data Access** and add `https://www.googleapis.com/auth/drive` if you need to list, download, and write files in existing folders. Run the OAuth login again with the same Desktop client:

```bash
CLOUDSDK_CONFIG="$HOME/.config/gcloud-pdd" gcloud auth application-default login \
  --client-id-file=credentials.json \
  --scopes=https://www.googleapis.com/auth/cloud-platform,https://www.googleapis.com/auth/drive
```

For read-only access to existing files, use `drive.readonly` instead of `drive`. To retain upload access for app-created files, request both `drive.readonly` and `drive.file`. These broader scopes remain subject to the signed-in account's Drive permissions and any organization policy. Restart FastAPI or MCP after signing in again so it uses the refreshed credentials. [Drive authorization scopes](https://developers.google.com/workspace/drive/api/guides/api-specific-auth)

## 2. Call it from the terminal

Run the following from the project directory. The first two commands create a CSV and a separate JSON object that describes it.

```bash
printf 'city,value\nMadrid,42\n' > dataset.csv
printf '{"source":"demo","rows":1,"tags":["example"]}\n' > dataset.metadata.json

uv run pdd upload dataset.csv --metadata dataset.metadata.json
uv run pdd ls --page-size 20
uv run pdd search 'data'
uv run pdd search 'dataset.csv' --exact
```

Copy the value of `id` from the upload response into `FILE_ID` and run:

```bash
FILE_ID='paste-the-id-here'
uv run pdd describe "$FILE_ID"
uv run pdd download "$FILE_ID" downloaded.csv
cmp dataset.csv downloaded.csv
```

`describe` returns the file information and the attached JSON under `metadata`. `download` writes the original bytes to the destination and leaves the JSON available through `describe`. Omit `--metadata` to upload the file alone. Use `--overwrite` on a download only when you want to replace the destination. If a listing returns `next_page_token`, get the next page with `uv run pdd list --page-token 'TOKEN'`.

`ls` is an alias for `list`. Both return immediate child files and folders by name. When no folder is configured, they start at the My Drive root. Items with `"is_folder": true` can be opened by passing their ID to `uv run pdd ls 'FOLDER_ID'`. Repeat the same folder and options when passing a page token.

Filename search uses a prefix by default. Use `--exact` for the complete filename, including its extension. Search honors the configured folder or a folder passed with `--folder-id`. Without a folder filter, it searches across accessible My Drive files. When a search returns `next_page_token`, repeat the query and options and pass that token as `--page-token`. [Drive search matching rules](https://developers.google.com/workspace/drive/api/guides/ref-search-terms)

### Create, rename, move, and delete

```bash
uv run pdd mkdir 'New Folder'               # create a subfolder
uv run pdd mkdir 'New Folder' 'FOLDER_ID'   # create inside a parent folder
uv run pdd rename 'FILE_ID' renamed.csv     # rename a file or folder
uv run pdd move 'FILE_ID' 'FOLDER_ID'       # move into another folder
uv run pdd delete 'FILE_ID'                 # permanently delete (alias: rm)
```

`rename`, `move`, and `delete` accept any file or folder `id`. `delete` removes
the item permanently (not Drive's trash), so confirm before using it.

## 3. Call it over HTTP

In a terminal with the Google credentials configured, run `uv run pdd serve`. Open [Swagger UI](http://127.0.0.1:8000/docs) to try the endpoints in your browser. You can use these calls from a second terminal:

```bash
BASE_URL='http://127.0.0.1:8000'
curl -fsS -F 'file=@dataset.csv' -F 'metadata_file=@dataset.metadata.json' \
  "$BASE_URL/v1/files"
curl -fsS "$BASE_URL/v1/files?page_size=20"
curl -fsS -G "$BASE_URL/v1/files" --data-urlencode 'folder_id=FOLDER_ID'
curl -fsS -G "$BASE_URL/v1/files" --data-urlencode 'query=data'

FILE_ID='paste-the-id-here'
curl -fsS "$BASE_URL/v1/files/$FILE_ID"
curl -fsS "$BASE_URL/v1/files/$FILE_ID/content" -o downloaded-http.csv
```

The upload accepts multipart form data. Supply `metadata_file` to attach a JSON file or `metadata` to send the JSON as a text field. If you start the server with `PDD_HTTP_TOKEN`, use **Authorize** in Swagger or add `-H "Authorization: Bearer $PDD_HTTP_TOKEN"` to each file request from a shell where that variable is set. The HTTP token controls access to the local API, and the server still uses its Google credential to access Drive.

## 4. Call it from an agent through MCP

Create a directory for files that the MCP host can access, then copy your data and metadata files there. Run `command -v uv` to find the executable path. Add the following server entry to a local MCP host that supports stdio, replacing the absolute paths:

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

The MCP host starts the process. Use these tool names and argument objects when calling it from an MCP client:

| Tool | Example arguments |
| --- | --- |
| `list_files` | `{"page_size": 20}` |
| `list_files` in a specific folder | `{"folder_id": "FOLDER_ID"}` |
| `search_files` | `{"query": "dataset.csv", "exact": true}` |
| `upload_file` | `{"path": "dataset.csv", "metadata_path": "dataset.metadata.json"}` |
| `describe_file` | `{"file_id": "FILE_ID"}` |
| `download_file` | `{"file_id": "FILE_ID", "destination": "downloaded-mcp.csv"}` |

For file transfers, paths are relative to `PDD_MCP_STAGE` on the machine running the server. Create the destination's parent directory first if you use a subdirectory. A prompt you can give the agent is “Use py-data-driver to upload the staged `dataset.csv` with `dataset.metadata.json`. Return the file ID and show the metadata.”

## 5. Call it from Python

Save this as `example.py` in the project directory and run `uv run python example.py` with the same Google credentials configured.

```python
from pathlib import Path

from pdd import create_driver

with create_driver() as driver:
    uploaded = driver.upload_path(Path("dataset.csv"), Path("dataset.metadata.json"))
    matches = driver.search_files("dataset")
    print([file.name for file in matches.items])
    details = driver.describe(uploaded.id)
    print(details.id, details.metadata)
    driver.download_path(details.id, Path("downloaded-python.csv"))
```

## Common issues

| Symptom | What to check |
| --- | --- |
| Google sign-in shows `403 org_internal` | Select the Cloud project that owns the OAuth client. Under **Google Auth Platform → Audience**, use **External** and add your personal Google account as a test user, or sign in with an account from the project's organization. [Google app audience settings](https://support.google.com/cloud/answer/15549945) |
| Google rejects the credentials | Point `PDD_GOOGLE_CREDENTIALS` to the authorized-user file printed by `gcloud`. If it has expired or been revoked, sign in again. |
| A folder filter returns `not_found` or a known file is missing | Set `PDD_GOOGLE_FOLDER_ID` to the part of the Drive folder URL after `/folders/` and before any `?` or `#`. For example, use `ABC123` from `https://drive.google.com/drive/folders/ABC123?dmr=1`. Then check that the signed-in account and OAuth scope can access the folder and its files. |
| The JSON upload fails | Supply a UTF-8 JSON object such as `{"source":"demo"}`. The default metadata limit is 64 KiB. |
| A native Google Doc or Sheet cannot be downloaded | Export it from Google Drive as a file, then use that exported file with `pdd`. |
| An MCP transfer reports a path error | Confirm that `PDD_MCP_STAGE` exists and use a relative path inside it. |
| The file is already on disk | Choose a new destination or intentionally enable overwrite. |

See the [README configuration reference](../README.md#configuration) for folder IDs, Shared Drives, bearer tokens, size limits, and JSON configuration. For the design and provider contract, see [Architecture](ARCHITECTURE.md) and the [Development guide](DEVELOPMENT.md); for the feature change log, see [docs/requirements](requirements/REQ-0.md).
