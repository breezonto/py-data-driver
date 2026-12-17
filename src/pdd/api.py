"""FastAPI routes for manual testing or integration."""

import hmac
from collections.abc import Iterator
from contextlib import asynccontextmanager
from tempfile import TemporaryFile
from typing import Annotated, BinaryIO
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.background import BackgroundTask

from .config import Settings
from .factory import create_driver
from .models import FileDetails, FileInfo, FilePage, InvalidInput, PddError
from .service import DataDriver, parse_metadata

_ERROR_STATUSES = {
    "invalid_input": 400,
    "too_large": 413,
    "not_found": 404,
    "conflict": 409,
    "auth_required": 503,
    "permission_denied": 403,
    "unsupported_file": 415,
    "provider_error": 502,
    "configuration_error": 503,
}
_bearer = HTTPBearer(auto_error=False)


def _download_chunks(stream: BinaryIO) -> Iterator[bytes]:
    try:
        while chunk := stream.read(1024 * 1024):
            yield chunk
    finally:
        stream.close()


def create_app(driver: DataDriver | None = None, *, settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if driver is not None:
            app.state.driver = driver
            yield
        else:
            with create_driver(settings) as active:
                app.state.driver = active
                yield

    app = FastAPI(title="py-data-driver", version="0.1.0", lifespan=lifespan)

    @app.exception_handler(PddError)
    async def handle_pdd_error(request: Request, exc: PddError) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}},
            status_code=_ERROR_STATUSES.get(exc.code, 500),
        )

    def get_driver(
        request: Request,
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    ) -> DataDriver:
        active = request.app.state.driver
        token = active.settings.http_token
        if token is not None and (
            credentials is None
            or not hmac.compare_digest(
                credentials.credentials.encode(), token.get_secret_value().encode()
            )
        ):
            raise HTTPException(
                401, "A valid bearer token is required.", {"WWW-Authenticate": "Bearer"}
            )
        return active

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/v1/files", status_code=201)
    def upload(
        active: Annotated[DataDriver, Depends(get_driver)],
        file: Annotated[UploadFile, File()],
        metadata: Annotated[str | None, Form()] = None,
        metadata_file: Annotated[UploadFile | None, File()] = None,
    ) -> FileDetails:
        if metadata is not None and metadata_file is not None:
            raise InvalidInput("Provide either metadata or metadata_file.")
        limit = active.settings.max_metadata_bytes
        if metadata_file is not None:
            raw = metadata_file.file.read(limit + 1)
        else:
            raw = metadata
        details = parse_metadata(raw, limit) if raw is not None else None
        mime_type = file.content_type.split(";", 1)[0].strip() if file.content_type else None
        return active.upload(
            file.file, name=file.filename or "", metadata=details, mime_type=mime_type
        )

    @app.get("/v1/files")
    def list_files(
        active: Annotated[DataDriver, Depends(get_driver)],
        page_size: Annotated[int, Query(ge=1, le=100)] = 100,
        page_token: str | None = None,
        folder_id: Annotated[
            str | None, Query(description="Override the configured folder ID.")
        ] = None,
        query: Annotated[str | None, Query(description="Search by filename prefix.")] = None,
        exact: Annotated[
            bool, Query(description="Match the complete filename when searching.")
        ] = False,
    ) -> FilePage:
        if query is not None:
            return active.search_files(
                query, exact=exact, folder_id=folder_id, page_size=page_size, page_token=page_token
            )
        return active.list_files(folder_id=folder_id, page_size=page_size, page_token=page_token)

    @app.get("/v1/files/{file_id}")
    def describe(file_id: str, active: Annotated[DataDriver, Depends(get_driver)]) -> FileDetails:
        return active.describe(file_id)

    @app.get("/v1/files/{file_id}/content", response_class=StreamingResponse)
    def download(
        file_id: str, active: Annotated[DataDriver, Depends(get_driver)]
    ) -> StreamingResponse:
        stream = TemporaryFile(mode="w+b")
        try:
            info = active.download(file_id, stream)
            size = stream.tell()
            stream.seek(0)
            filename = quote(info.name, safe="")
            return StreamingResponse(
                _download_chunks(stream),
                media_type=info.mime_type,
                headers={
                    "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
                    "Content-Length": str(size),
                    "X-Content-Type-Options": "nosniff",
                },
                background=BackgroundTask(stream.close),
            )
        except BaseException:
            stream.close()
            raise

    @app.post("/v1/folders", status_code=201)
    def create_folder(
        active: Annotated[DataDriver, Depends(get_driver)],
        name: Annotated[str, Query()],
        folder_id: Annotated[
            str | None, Query(description="Parent folder ID; defaults to the configured folder.")
        ] = None,
    ) -> FileDetails:
        return active.create_folder(name, folder_id=folder_id)

    @app.patch("/v1/files/{file_id}")
    def rename(
        file_id: str,
        active: Annotated[DataDriver, Depends(get_driver)],
        name: Annotated[str, Query()],
    ) -> FileDetails:
        return active.rename(file_id, name)

    @app.post("/v1/files/{file_id}/move")
    def move(
        file_id: str,
        active: Annotated[DataDriver, Depends(get_driver)],
        folder_id: Annotated[str, Query()],
    ) -> FileDetails:
        return active.move(file_id, folder_id)

    @app.delete("/v1/files/{file_id}")
    def delete(file_id: str, active: Annotated[DataDriver, Depends(get_driver)]) -> FileInfo:
        return active.delete(file_id)

    return app


app = create_app()
