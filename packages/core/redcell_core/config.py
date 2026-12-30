import re
from pathlib import Path
from urllib.parse import quote, unquote

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# repo-root .env (three levels up), loaded whatever dir a process starts in
_ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"

_DEV_ADMIN_PASSWORD = "admin"
_DEV_DATABASE_PASSWORD = "redcell"
_DEV_SECRETS_DIR = _ROOT_ENV.parent / ".redcell-dev-secrets"

_URL_LOGIN = re.compile(r"^(?P<scheme>[\w+.-]+://)(?:(?P<user>[^:/@]*)(?::(?P<password>[^@]*))?@)?")


def url_password(url: str) -> str:
    match = _URL_LOGIN.match(url)
    return unquote(match["password"] or "") if match else ""


def with_url_password(url: str, password: str) -> str:
    return _URL_LOGIN.sub(lambda m: f"{m['scheme']}{m['user'] or ''}:{quote(password, safe='')}@", url, count=1)


def _read_file(path: str | None) -> str:
    if not path:
        return ""
    try:
        return Path(path).read_text().strip()
    except OSError:
        return ""


def _gen_fernet() -> str:
    from cryptography.fernet import Fernet
    return Fernet.generate_key().decode()


def _gen_token() -> str:
    import secrets
    return secrets.token_urlsafe(48)


def _dev_secret(name: str, generator) -> str:
    try:
        _DEV_SECRETS_DIR.mkdir(parents=True, exist_ok=True)
        f = _DEV_SECRETS_DIR / name
        existing = f.read_text().strip() if f.exists() else ""
        if existing:
            return existing
        value = generator()
        f.write_text(value)
        return value
    except OSError:
        return generator()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="REDCELL_", env_file=str(_ROOT_ENV), extra="ignore",
                                      hide_input_in_errors=True)

    env: str = "dev"
    api_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:5183"

    database_url: str = "postgresql+asyncpg://redcell:redcell@localhost:5432/redcell"
    database_password_file: str | None = None
    redis_url: str = "redis://localhost:6379/0"
    redis_password_file: str | None = None
    run_mode: str = "live"  # live | sim (sim replays canned output, runs no tools)
    redis_connect_attempts: int = 5
    redis_connect_delay: float = 1.0
    # reverse-shell callback address. listener runs on the worker host; a Docker
    # target reaches it via host.docker.internal.
    callback_host: str = "host.docker.internal"
    callback_port_min: int = 4444
    callback_port_max: int = 4464
    llm_num_retries: int = 2
    llm_timeout_seconds: float = 120.0
    rate_limit_enabled: bool = True
    worker_max_jobs: int = 10
    planning_footprint_calls: int = 20
    planning_cost_cap_usd: float = 0.5
    upload_max_mb: float = 100
    attachment_image_max_mb: float = 10
    attachment_file_max_mb: float = 25
    attachment_audio_max_mb: float = 25
    attachment_video_max_mb: float = 25

    admin_username: str = "admin"
    admin_password: str = ""
    admin_password_file: str | None = None
    jwt_secret: str = ""
    jwt_secret_file: str | None = None
    jwt_ttl_hours: int = 168
    # Fernet key (urlsafe base64, 32 bytes). Override in production.
    secret_key: str = ""
    secret_key_file: str | None = None
    cookie_secure: bool | None = None

    s3_endpoint: str = "http://localhost:8333"
    s3_access_key: str = "redcelldev"
    s3_access_key_file: str | None = None
    s3_secret_key: str = "redcelldevsecret"
    s3_secret_key_file: str | None = None
    s3_region: str = "us-east-1"
    s3_public_base_url: str | None = None
    s3_presign_endpoint: str | None = None

    checkpoint_enabled: bool = True

    embed_cache: str = ""
    embed_offline: bool = False
    embed_threads: int = 1
    embed_idle_seconds: int = 300
    embed_min_free_mb: int = 200

    # Directory of user-supplied SKILL.md playbooks (issue #299). Empty means none.
    skills_dir: str = ""
    default_plugins: str = "martian56/redcell-skills"
    github_token: SecretStr = SecretStr("")

    bucket_uploads: str = "uploads"
    bucket_loot: str = "loot"
    bucket_reports: str = "reports"
    bucket_public: str = "public"
    presign_ttl_seconds: int = 600

    @property
    def secure_cookies(self) -> bool:
        return self.cookie_secure if self.cookie_secure is not None else self.env != "dev"

    @model_validator(mode="after")
    def _resolve_secrets(self) -> "Settings":
        self.secret_key = self.secret_key.strip()
        self.jwt_secret = self.jwt_secret.strip()
        self.admin_password = self.admin_password.strip()
        if not self.secret_key:
            self.secret_key = _read_file(self.secret_key_file) or (
                _dev_secret("secret_key", _gen_fernet) if self.env == "dev" else "")
        if not self.jwt_secret:
            self.jwt_secret = _read_file(self.jwt_secret_file) or (
                _dev_secret("jwt_secret", _gen_token) if self.env == "dev" else "")
        if not self.admin_password:
            self.admin_password = _read_file(self.admin_password_file) or (
                _DEV_ADMIN_PASSWORD if self.env == "dev" else "")
        if ak := _read_file(self.s3_access_key_file):
            self.s3_access_key = ak
        if sk := _read_file(self.s3_secret_key_file):
            self.s3_secret_key = sk
        if url_password(self.database_url) in ("", _DEV_DATABASE_PASSWORD) and (
                db_password := _read_file(self.database_password_file)):
            self.database_url = with_url_password(self.database_url, db_password)
        if not url_password(self.redis_url) and (redis_password := _read_file(self.redis_password_file)):
            self.redis_url = with_url_password(self.redis_url, redis_password)
        if self.env != "dev":
            insecure = [name for name, ok in (
                ("REDCELL_SECRET_KEY", bool(self.secret_key)),
                ("REDCELL_JWT_SECRET", bool(self.jwt_secret)),
                ("REDCELL_ADMIN_PASSWORD", self.admin_password not in ("", _DEV_ADMIN_PASSWORD)),
                ("REDCELL_S3_ACCESS_KEY", self.s3_access_key not in ("", "redcelldev")),
                ("REDCELL_S3_SECRET_KEY", self.s3_secret_key not in ("", "redcelldevsecret")),
                ("REDCELL_DATABASE_URL", url_password(self.database_url) not in ("", _DEV_DATABASE_PASSWORD)),
                ("REDCELL_REDIS_URL", bool(url_password(self.redis_url))),
            ) if not ok]
            if insecure:
                hint = (". The database and Redis passwords are generated by docker-compose.yml: run `git pull` "
                        "and `docker compose up -d` in the checkout, or set your own password in the URL"
                        if {"REDCELL_DATABASE_URL", "REDCELL_REDIS_URL"} & set(insecure) else "")
                raise ValueError(
                    f"env={self.env!r} requires real values (not the dev defaults) for: "
                    f"{', '.join(insecure)}{hint}")
        return self

    @model_validator(mode="after")
    def _validate_callback_ports(self) -> "Settings":
        lo, hi = self.callback_port_min, self.callback_port_max
        if not (1 <= lo <= 65535 and 1 <= hi <= 65535):
            raise ValueError("REDCELL_CALLBACK_PORT_MIN/MAX must be within 1-65535")
        if lo > hi:
            raise ValueError("REDCELL_CALLBACK_PORT_MIN must not exceed REDCELL_CALLBACK_PORT_MAX")
        return self

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def public_base_url(self) -> str:
        return self.s3_public_base_url or f"{self.s3_endpoint}/{self.bucket_public}"


settings = Settings()
