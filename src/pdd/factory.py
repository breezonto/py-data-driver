"""Provider selection for the built-in transports."""

from .config import Settings, load_settings
from .providers.google_drive import GoogleDriveProvider
from .service import DataDriver


def create_driver(settings: Settings | None = None) -> DataDriver:
    settings = settings or load_settings()
    return DataDriver(GoogleDriveProvider(settings), settings)
