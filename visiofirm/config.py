"""Runtime configuration for VisioFirm.

Every field can be overridden with a ``VISIOFIRM_``-prefixed environment
variable (``VISIOFIRM_HOST``, ``VISIOFIRM_DEVICE``, ...). Defaults describe a
single-user instance bound to localhost; ``host``, ``secret_key`` and
``secure_cookies`` are the knobs you change to expose one.

Three sources, least important first: the file ``visiofirm config set`` writes
in the cache directory, a project-local ``.env``, then the environment. So a
deployment can set one variable without losing the rest of its configuration,
and ``visiofirm setup`` can persist answers without touching the environment.
"""

from __future__ import annotations

import os
import platform
import secrets
import stat
import threading
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from visiofirm.domain import SetupType

DevicePreference = Literal["auto", "cpu", "cuda", "mps"]
JobBackendName = Literal["inprocess", "redis"]


def managed_config_file() -> Path:
    """Where ``visiofirm config set`` and ``visiofirm setup`` write."""
    override = (os.environ.get("VISIOFIRM_CACHE_DIR") or "").strip()
    base = Path(override) if override else _default_cache_dir()
    return base / "visiofirm.env"


def _default_cache_dir() -> Path:
    """Per-platform cache root, matching the historical VisioFirm location."""
    system = platform.system()
    if system == "Windows":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif system == "Darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "visiofirm_cache"


# Two first requests at once must not each make a signing key.
_key_lock = threading.Lock()


class Settings(BaseSettings):
    """Validated application settings."""

    model_config = SettingsConfigDict(
        env_prefix="VISIOFIRM_",
        # Later files win, and real environment variables win over both.
        env_file=(managed_config_file(), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    cache_dir: Path = Field(default_factory=_default_cache_dir)

    @field_validator("cache_dir", mode="before")
    @classmethod
    def _blank_cache_is_default(cls, value: object) -> object:
        """A blank ``VISIOFIRM_CACHE_DIR`` means unset, as ``managed_config_file`` reads it.

        ``Path("")`` is the working directory: a blank value used to put a whole
        install (database, secret key, projects) in whatever folder a command
        ran from, while settings were still read from the default location.
        """
        return _default_cache_dir() if isinstance(value, str) and not value.strip() else value

    @field_validator(
        "secret_key", "database_url_override", "media_accel_prefix", "sentry_dsn", "trace_url", mode="before"
    )
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        """An empty string means "not configured", not "configured as empty".

        Docker Compose's map form always defines a variable, substituting an
        empty string when the host has not set it. Without this, an unset
        ``VISIOFIRM_SECRET_KEY`` arrived as ``""``, the generate-and-persist
        path never ran, and every sign-in failed on an empty HMAC key.
        """
        return None if isinstance(value, str) and not value.strip() else value

    # --- storage ----------------------------------------------------------
    database_url_override: str | None = Field(
        default=None,
        alias="VISIOFIRM_DATABASE_URL",
        description=(
            "SQLAlchemy URL. Unset, a single SQLite file in the cache directory. "
            "A server points this at PostgreSQL, e.g. "
            "postgresql+psycopg://visiofirm:secret@db/visiofirm"
        ),
    )

    # --- server -----------------------------------------------------------
    host: str = "127.0.0.1"
    port: int = Field(default=0, ge=0, le=65535, description="0 picks the first free port from 8000.")
    secret_key: SecretStr | None = Field(default=None, description="Omit to use a generated, persisted key.")
    token_ttl_days: int = Field(default=15, gt=0)
    secure_cookies: bool = Field(
        default=False, description="Set behind TLS so cookies carry the Secure flag."
    )
    max_upload_bytes: int = Field(default=20 * 1024 * 1024, gt=0)
    media_max_age: int = Field(
        default=3600,
        ge=0,
        description="Cache-Control max-age for project media, in seconds.",
    )
    media_accel_prefix: str | None = Field(
        default=None,
        description=(
            "Internal nginx location that serves project files, e.g. '/_media'. "
            "When set, VisioFirm still authorises and resolves the path but hands "
            "the transfer to nginx via X-Accel-Redirect instead of streaming it."
        ),
    )

    # --- background jobs --------------------------------------------------
    job_backend: JobBackendName = Field(
        default="inprocess",
        description="'inprocess' runs jobs in the web process; 'redis' hands them to visiofirm worker.",
    )
    redis_url: str = Field(
        default="redis://localhost:6379/0", description="Used when job_backend is 'redis'."
    )
    job_workers: int = Field(default=2, ge=1, description="In-process job threads.")
    job_history: int = Field(default=100, ge=1, description="Finished jobs kept in memory.")
    job_history_seconds: int = Field(default=3600, ge=60, description="How long Redis keeps a finished job.")

    # --- errors and tracing ----------------------------------------------
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = Field(
        default="INFO", description="Level of <cache>/logs/visiofirm.jsonl and of the console."
    )
    sentry_dsn: SecretStr | None = Field(
        default=None,
        description="Also send errors to Sentry, redacted; needs pip install 'visiofirm[sentry]'. Off when unset.",
    )
    trace_url: str | None = Field(
        default=None,
        description=(
            "Link an incident to its trace, e.g. 'https://jaeger.example/trace/{trace_id}'. "
            "Tracing itself is on when OTEL_EXPORTER_OTLP_ENDPOINT is set and the 'otel' extra is installed."
        ),
    )

    # --- inference --------------------------------------------------------
    device: DevicePreference = "auto"
    batch_size: int = Field(default=0, ge=0, description="0 selects a per-device default.")
    detector_image_size: int = Field(
        default=800, ge=320, description="Long-edge resize for open-vocabulary detection."
    )
    torch_threads: int = Field(default=0, ge=0, description="0 keeps the PyTorch default.")

    # --- directory layout -------------------------------------------------
    @property
    def projects_dir(self) -> Path:
        return self.cache_dir / "projects"

    @property
    def weights_dir(self) -> Path:
        return self.cache_dir / "weights"

    @property
    def tmp_dir(self) -> Path:
        return self.cache_dir / "tmp"

    @property
    def uploads_dir(self) -> Path:
        return self.cache_dir / "uploads"

    @property
    def database_kind(self) -> str:
        """``PostgreSQL`` or ``SQLite``, for people and bug reports."""
        return "PostgreSQL" if self.database_url.startswith("postgresql") else "SQLite"

    @property
    def logs_dir(self) -> Path:
        """visiofirm.jsonl and its rotations."""
        return self.cache_dir / "logs"

    @property
    def database_file(self) -> Path:
        """Where the default SQLite database lives."""
        return self.cache_dir / "visiofirm.db"

    @property
    def database_url(self) -> str:
        """The configured backend, defaulting to one local SQLite file."""
        if self.database_url_override:
            return self.database_url_override
        return f"sqlite+pysqlite:///{self.database_file}"

    @property
    def users_db(self) -> Path:
        """Pre-1.4 accounts database, read once by the importer."""
        return self.cache_dir / "users.db"

    @property
    def secret_key_file(self) -> Path:
        return self.cache_dir / "secret.key"

    @property
    def config_file(self) -> Path:
        """The file the CLI persists settings into."""
        return self.cache_dir / "visiofirm.env"

    def ensure_layout(self) -> None:
        """Create the directory tree. Safe to call repeatedly."""
        for directory in (
            self.cache_dir,
            self.projects_dir,
            self.weights_dir,
            self.tmp_dir,
            self.uploads_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    def resolve_secret_key(self) -> str:
        """Return the configured signing key, generating a persistent one if unset.

        The generated key lives in ``secret.key`` with owner-only permissions so
        sessions survive a restart without ever being baked into the source.
        """
        if self.secret_key is not None:
            return self.secret_key.get_secret_value()

        key_file = self.secret_key_file
        with _key_lock:
            if key_file.exists():
                existing = key_file.read_text(encoding="utf-8").strip()
                if existing:
                    return existing

            key_file.parent.mkdir(parents=True, exist_ok=True)
            generated = secrets.token_hex(32)
            key_file.write_text(generated, encoding="utf-8")
            key_file.chmod(stat.S_IRUSR | stat.S_IWUSR)
            return generated


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings singleton."""
    settings = Settings()
    settings.ensure_layout()
    return settings


# ---------------------------------------------------------------------------
# Transitional shims.
#
# The pre-1.4 layout stored projects directly in the cache root, alongside
# ``weights/`` and ``tmp/``.  These module-level names keep the legacy modules
# importable while they are ported onto ``Settings``; they are removed once the
# port lands, together with the ``migrate_layout`` step that moves project
# folders under ``projects/``.
# ---------------------------------------------------------------------------


def get_cache_folder() -> str:
    """Deprecated: use ``get_settings().cache_dir``.

    Routed through Settings so VISIOFIRM_CACHE_DIR redirects the legacy modules
    too -- otherwise half the app would honour the setting and half would not.
    """
    return str(get_settings().cache_dir)


# Projects moved under ``projects/`` in 1.4; visiofirm.migrate.migrate_layout
# relocates existing ones on startup.  The legacy modules read this constant,
# so it points at the new location and both halves agree during the port.
PROJECTS_FOLDER = str(get_settings().projects_dir)
WEIGHTS_FOLDER = str(get_settings().weights_dir)
TMP_FOLDER = str(get_settings().tmp_dir)

VALID_IMAGE_EXTENSIONS = {".webp", ".jpg", ".jpeg", ".JPG", ".JPEG", ".png", ".avif"}
VALID_VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv"}
# Point clouds and meshes, for 3D Scene projects.
VALID_SCENE_EXTENSIONS = {".ply", ".pcd", ".las", ".laz", ".obj", ".glb", ".gltf", ".stl"}
# What a project made from a local folder of images may be: every type but a 3D
# scene's, whose files are not images.
VALID_SETUP_TYPES = {t.value for t in SetupType if t.preset_type and not t.is_scene}
VALID_IMAGE_FORMATS = {"COCO", "YOLO", "PASCAL_VOC", "CSV", "MASK", "KITTI_3D", "NUSCENES"}
VALID_VIDEO_FORMATS = {"COCO_VIDEO", "MOT", "COCO_SEG_VIDEO", "MASK_SEQUENCE", "MASK_VIDEO"}
