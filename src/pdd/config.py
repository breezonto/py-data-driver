"""Settings loaded from JSON and PDD_* environment variables."""

import json
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, model_validator

from .models import ConfigurationError


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    provider: Literal["google_drive"] = "google_drive"
    google_credentials: Path | None = None
    google_access_token: SecretStr | None = None
    google_folder_id: str | None = None
    google_shared_drive_id: str | None = None
    google_timeout_seconds: int = Field(default=60, gt=0)
    max_upload_bytes: int = Field(default=1024**3, gt=0)
    max_metadata_bytes: int = Field(default=64 * 1024, gt=0, le=1024**2)
    mcp_stage: Path | None = None
    http_token: SecretStr | None = None

    @model_validator(mode="after")
    def check_settings(self) -> "Settings":
        if self.google_shared_drive_id and not self.google_folder_id:
            raise ValueError("google_shared_drive_id requires google_folder_id")
        for secret in (self.http_token, self.google_access_token):
            if secret is not None and not secret.get_secret_value().strip():
                raise ValueError("tokens must contain a non-whitespace value")
        return self


_PATH_FIELDS = ("google_credentials", "mcp_stage")


def load_settings(config: Path | None = None) -> Settings:
    config_env = os.environ.get("PDD_CONFIG")
    config_path = config or (Path(config_env) if config_env else Path("pdd.json"))
    try:
        # Validate the merged settings so an environment override can fill in a required value.
        values = {}
        if config is not None or config_env or config_path.is_file():
            values = json.loads(config_path.expanduser().read_text(encoding="utf-8"))
            if not isinstance(values, dict):
                raise ValueError("configuration must be a JSON object")
        for name in Settings.model_fields:
            env_name = f"PDD_{name.upper()}"
            if env_name in os.environ:
                value = os.environ[env_name]
                values[name] = value
                if name in _PATH_FIELDS:
                    values[name] = str(Path(value).expanduser().absolute())
        for name in _PATH_FIELDS:
            default = Settings.model_fields[name].default
            value = values.get(name, default)
            if value is not None:
                values[name] = config_path.expanduser().absolute().parent / Path(value).expanduser()
        return Settings.model_validate(values)
    except ValidationError as exc:
        fields = ", ".join(".".join(map(str, error["loc"])) or "settings" for error in exc.errors())
        raise ConfigurationError(f"Invalid settings fields: {fields}") from exc
    except (OSError, ValueError, TypeError) as exc:
        raise ConfigurationError(f"Could not load configuration from {config_path}.") from exc
