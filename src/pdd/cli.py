"""Command-line entry point with JSON results."""

import argparse
import json
import sys
from pathlib import Path

from .config import load_settings
from .factory import create_driver
from .models import ConfigurationError, PddError


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pdd")
    parser.add_argument("--config", type=Path, help="Path to a PDD JSON configuration file.")
    commands = parser.add_subparsers(dest="command", required=True)

    upload = commands.add_parser("upload", help="Upload a file with optional JSON metadata.")
    upload.add_argument("file", type=Path)
    upload.add_argument("--metadata", type=Path)
    listing = commands.add_parser(
        "list", aliases=["ls"], help="List files and subfolders in a folder."
    )
    listing.add_argument("folder_id", nargs="?", help="Override the configured folder ID.")
    listing.add_argument("--page-size", type=int, default=100)
    listing.add_argument("--page-token")
    search = commands.add_parser("search", help="Find files by filename prefix or exact name.")
    search.add_argument("query")
    search.add_argument("--exact", action="store_true", help="Match the complete filename.")
    search.add_argument("--folder-id", help="Search files directly inside this folder.")
    search.add_argument("--page-size", type=int, default=100)
    search.add_argument("--page-token")
    describe = commands.add_parser("describe", help="Show file information and JSON metadata.")
    describe.add_argument("id")
    download = commands.add_parser("download", help="Download a file to a local path.")
    download.add_argument("id")
    download.add_argument("destination", type=Path)
    download.add_argument("--overwrite", action="store_true")
    mkdir = commands.add_parser("mkdir", help="Create a subfolder.")
    mkdir.add_argument("name")
    mkdir.add_argument(
        "folder_id", nargs="?", help="Parent folder ID; defaults to the configured folder."
    )
    rename = commands.add_parser("rename", help="Rename a file or folder.")
    rename.add_argument("id")
    rename.add_argument("name")
    move = commands.add_parser("move", help="Move a file or folder into another folder.")
    move.add_argument("id")
    move.add_argument("folder_id")
    delete = commands.add_parser(
        "delete", aliases=["rm"], help="Permanently delete a file or folder."
    )
    delete.add_argument("id")
    commands.add_parser("mcp", help="Run the stdio MCP server.")
    serve = commands.add_parser("serve", help="Run the FastAPI manual test server.")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        settings = load_settings(args.config)
        if args.command == "serve":
            import uvicorn

            from .api import create_app

            if args.host not in {"127.0.0.1", "::1", "localhost"} and settings.http_token is None:
                raise ConfigurationError("Set PDD_HTTP_TOKEN to listen on a non-loopback address.")
            uvicorn.run(create_app(settings=settings), host=args.host, port=args.port)
            return 0
        if args.command == "mcp":
            from .mcp_server import create_mcp

            with create_driver(settings) as driver:
                create_mcp(driver).run(transport="stdio")
            return 0
        with create_driver(settings) as driver:
            match args.command:
                case "upload":
                    result = driver.upload_path(args.file, args.metadata)
                case "list" | "ls":
                    result = driver.list_files(
                        folder_id=args.folder_id,
                        page_size=args.page_size,
                        page_token=args.page_token,
                    )
                case "search":
                    result = driver.search_files(
                        args.query,
                        exact=args.exact,
                        folder_id=args.folder_id,
                        page_size=args.page_size,
                        page_token=args.page_token,
                    )
                case "describe":
                    result = driver.describe(args.id)
                case "download":
                    result = driver.download_path(
                        args.id, args.destination, overwrite=args.overwrite
                    )
                case "mkdir":
                    result = driver.create_folder(args.name, folder_id=args.folder_id)
                case "rename":
                    result = driver.rename(args.id, args.name)
                case "move":
                    result = driver.move(args.id, args.folder_id)
                case "delete" | "rm":
                    result = driver.delete(args.id)
        print(result.model_dump_json())
        return 0
    except (PddError, OSError) as exc:
        code = exc.code if isinstance(exc, PddError) else "local_io"
        print(json.dumps({"error": {"code": code, "message": str(exc)}}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
