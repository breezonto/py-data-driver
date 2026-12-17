"""Typed tools for local stdio MCP hosts."""

from pathlib import Path

from mcp.server.fastmcp import FastMCP

from .factory import create_driver
from .models import ConfigurationError, FileDetails, FileInfo, FilePage, InvalidInput
from .service import DataDriver


def _stage_path(stage: Path | None, value: str) -> Path:
    if stage is None:
        raise ConfigurationError("Set PDD_MCP_STAGE to enable local file transfers.")
    root = stage.resolve()
    if not root.is_dir():
        raise ConfigurationError("PDD_MCP_STAGE must be an existing directory.")
    path = Path(value)
    if path.is_absolute():
        raise InvalidInput("MCP paths must be relative to PDD_MCP_STAGE.")
    candidate = (root / path).resolve()
    if candidate == root or not candidate.is_relative_to(root):
        raise InvalidInput("The file must be inside PDD_MCP_STAGE.")
    return candidate


def create_mcp(driver: DataDriver) -> FastMCP:
    server = FastMCP(
        "py-data-driver",
        instructions=(
            "Use search_files to find files by name and describe_file to read their JSON metadata. "
            "Transfers use paths relative to the MCP server's configured staging directory."
        ),
    )
    stage = driver.settings.mcp_stage

    @server.tool()
    def list_files(
        page_size: int = 100, page_token: str | None = None, folder_id: str | None = None
    ) -> FilePage:
        """List immediate child files and folders. Use a returned folder ID to browse into it."""
        return driver.list_files(folder_id=folder_id, page_size=page_size, page_token=page_token)

    @server.tool()
    def search_files(
        query: str,
        exact: bool = False,
        page_size: int = 100,
        page_token: str | None = None,
        folder_id: str | None = None,
    ) -> FilePage:
        """Find files by filename prefix. Set exact to match the complete filename."""
        return driver.search_files(
            query, exact=exact, folder_id=folder_id, page_size=page_size, page_token=page_token
        )

    @server.tool()
    def describe_file(file_id: str) -> FileDetails:
        """Read a file's metadata and information using its opaque ID."""
        return driver.describe(file_id)

    @server.tool()
    def upload_file(path: str, metadata_path: str | None = None) -> FileDetails:
        """Upload a staged file and optionally attach a staged UTF-8 JSON object."""
        source = _stage_path(stage, path)
        metadata = _stage_path(stage, metadata_path) if metadata_path is not None else None
        return driver.upload_path(source, metadata)

    @server.tool()
    def download_file(file_id: str, destination: str, overwrite: bool = False) -> FileInfo:
        """Download a cloud file into the stage. Its parent directory must exist."""
        return driver.download_path(file_id, _stage_path(stage, destination), overwrite=overwrite)

    @server.tool()
    def create_folder(name: str, folder_id: str | None = None) -> FileDetails:
        """Create a subfolder, optionally inside a parent folder, and return its information."""
        return driver.create_folder(name, folder_id=folder_id)

    @server.tool()
    def rename(file_id: str, name: str) -> FileDetails:
        """Rename a file or folder using its opaque ID."""
        return driver.rename(file_id, name)

    @server.tool()
    def move(file_id: str, folder_id: str) -> FileDetails:
        """Move a file or folder into another folder."""
        return driver.move(file_id, folder_id)

    @server.tool()
    def delete(file_id: str) -> FileInfo:
        """Permanently delete a file or folder using its opaque ID."""
        return driver.delete(file_id)

    return server


def main() -> None:
    with create_driver() as driver:
        create_mcp(driver).run(transport="stdio")
