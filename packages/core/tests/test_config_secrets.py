import pytest
import redcell_core.config as config
from cryptography.fernet import Fernet
from pydantic import ValidationError
from redcell_core.config import Settings, url_password, with_url_password

DATABASE_URL = "postgresql+asyncpg://redcell:a-real-password@db:5432/redcell"
DEFAULT_DATABASE_URL = "postgresql+asyncpg://redcell:redcell@db:5432/redcell"
REAL = {"env": "production", "secret_key": "k", "jwt_secret": "j", "admin_password": "pw",
        "s3_access_key": "real-access", "s3_secret_key": "real-secret", "database_url": DATABASE_URL,
        "redis_url": "redis://:a-real-password@redis:6379/0"}
REDIS_URL = REAL["redis_url"]


def test_dev_generates_and_persists_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "_DEV_SECRETS_DIR", tmp_path)
    s1 = Settings(env="dev", secret_key="", jwt_secret="", admin_password="")
    Fernet(s1.secret_key.encode())
    assert s1.jwt_secret
    assert s1.admin_password == "admin"
    assert s1.secure_cookies is False

    s2 = Settings(env="dev", secret_key="", jwt_secret="", admin_password="")
    assert s2.secret_key == s1.secret_key
    assert s2.jwt_secret == s1.jwt_secret


def test_non_dev_rejects_missing_secrets():
    with pytest.raises(ValidationError) as exc:
        Settings(env="production", secret_key="", jwt_secret="", admin_password="")
    msg = str(exc.value)
    assert "REDCELL_SECRET_KEY" in msg
    assert "REDCELL_JWT_SECRET" in msg
    assert "REDCELL_ADMIN_PASSWORD" in msg


def test_non_dev_rejects_default_admin_password():
    with pytest.raises(ValidationError) as exc:
        Settings(env="production", secret_key="k", jwt_secret="j", admin_password="admin")
    assert "REDCELL_ADMIN_PASSWORD" in str(exc.value)


def test_non_dev_rejects_whitespace_secrets():
    with pytest.raises(ValidationError) as exc:
        Settings(env="production", secret_key="   ", jwt_secret="\t", admin_password="  admin  ")
    msg = str(exc.value)
    assert "REDCELL_SECRET_KEY" in msg
    assert "REDCELL_JWT_SECRET" in msg
    assert "REDCELL_ADMIN_PASSWORD" in msg


def test_non_dev_accepts_real_secrets():
    s = Settings(env="production", jwt_secret="a-real-jwt-secret",
                 secret_key="a-real-fernet-key", admin_password="a-strong-password",
                 s3_access_key="real-access", s3_secret_key="real-secret", database_url=DATABASE_URL, redis_url=REDIS_URL)
    assert s.secure_cookies is True


def test_non_dev_rejects_default_s3_credentials():
    with pytest.raises(ValidationError) as exc:
        Settings(env="production", secret_key="k", jwt_secret="j", admin_password="pw")
    msg = str(exc.value)
    assert "REDCELL_S3_ACCESS_KEY" in msg
    assert "REDCELL_S3_SECRET_KEY" in msg


def test_non_dev_reads_s3_credential_files(tmp_path):
    ak = tmp_path / "s3_access_key"
    sk = tmp_path / "s3_secret_key"
    ak.write_text("filed-access\n")
    sk.write_text("filed-secret\n")
    s = Settings(env="production", secret_key="k", jwt_secret="j", admin_password="pw",
                 s3_access_key_file=str(ak), s3_secret_key_file=str(sk), database_url=DATABASE_URL, redis_url=REDIS_URL)
    assert s.s3_access_key == "filed-access"
    assert s.s3_secret_key == "filed-secret"


def test_secret_files_are_read(tmp_path):
    sk = tmp_path / "secret_key"
    jw = tmp_path / "jwt_secret"
    pw = tmp_path / "admin_password"
    sk.write_text("filed-fernet-key\n")
    jw.write_text("filed-jwt-secret\n")
    pw.write_text("filed-admin-password\n")
    s = Settings(env="production", secret_key="", jwt_secret="", admin_password="",
                 secret_key_file=str(sk), jwt_secret_file=str(jw), admin_password_file=str(pw),
                 s3_access_key="real-access", s3_secret_key="real-secret", database_url=DATABASE_URL, redis_url=REDIS_URL)
    assert s.secret_key == "filed-fernet-key"
    assert s.jwt_secret == "filed-jwt-secret"
    assert s.admin_password == "filed-admin-password"


def test_explicit_env_beats_file(tmp_path):
    sk = tmp_path / "secret_key"
    sk.write_text("from-file")
    s = Settings(env="production", secret_key="from-env", jwt_secret="x", admin_password="y",
                 secret_key_file=str(sk), s3_access_key="real-access", s3_secret_key="real-secret", database_url=DATABASE_URL, redis_url=REDIS_URL)
    assert s.secret_key == "from-env"


def test_cookie_secure_override():
    s = Settings(env="production", jwt_secret="x", secret_key="y", admin_password="z",
                 s3_access_key="real-access", s3_secret_key="real-secret", database_url=DATABASE_URL,
                 redis_url=REDIS_URL, cookie_secure=False)
    assert s.secure_cookies is False


@pytest.mark.parametrize("url", [
    DEFAULT_DATABASE_URL,
    "postgresql+asyncpg://redcell@db:5432/redcell",
    "postgresql+asyncpg://db:5432/redcell",
])
def test_non_dev_rejects_a_default_or_missing_database_password(url):
    with pytest.raises(ValidationError) as exc:
        Settings(**{**REAL, "database_url": url})
    assert "REDCELL_DATABASE_URL" in str(exc.value)
    assert "docker compose up -d" in str(exc.value)


def test_non_dev_rejects_the_default_database_password_when_the_file_is_missing(tmp_path):
    with pytest.raises(ValidationError) as exc:
        Settings(**{**REAL, "database_url": DEFAULT_DATABASE_URL,
                    "database_password_file": str(tmp_path / "gone")})
    assert "REDCELL_DATABASE_URL" in str(exc.value)


def test_a_refused_start_does_not_print_the_other_secrets():
    with pytest.raises(ValidationError) as exc:
        Settings(**{**REAL, "database_url": DEFAULT_DATABASE_URL, "s3_secret_key": "real-s3-secret"})
    assert "real-s3-secret" not in str(exc.value)


def test_non_dev_rejects_redis_without_a_password():
    with pytest.raises(ValidationError) as exc:
        Settings(**{**REAL, "redis_url": "redis://redis:6379/0"})
    assert "REDCELL_REDIS_URL" in str(exc.value) and "REDCELL_DATABASE_URL" not in str(exc.value)


def test_dev_keeps_redis_without_a_password():
    assert Settings(env="dev", redis_url="redis://localhost:6379/0").redis_url == "redis://localhost:6379/0"


@pytest.mark.parametrize("password", ["plain-token_1", "p@ss/w:rd#1 +%41?"])
def test_the_redis_password_file_is_used_by_every_client(tmp_path, monkeypatch, password):
    import redis.asyncio as redis
    from redcell_core import queue

    file = tmp_path / "redis_password"
    file.write_text(f"{password}\n")
    s = Settings(**{**REAL, "redis_url": "redis://redis:6379/0", "redis_password_file": str(file)})
    client = redis.from_url(s.redis_url).connection_pool.connection_kwargs
    assert (client["host"], client["port"], client["db"], client["password"]) == ("redis", 6379, 0, password)

    monkeypatch.setattr(queue.settings, "redis_url", s.redis_url)
    jobs = queue.redis_settings()
    assert (jobs.host, jobs.port, jobs.database, jobs.username, jobs.password) == ("redis", 6379, 0, None, password)


def test_a_redis_password_in_the_url_beats_the_file(tmp_path):
    file = tmp_path / "redis_password"
    file.write_text("generated")
    assert Settings(**{**REAL, "redis_password_file": str(file)}).redis_url == REDIS_URL


def test_dev_keeps_the_default_database_password():
    assert Settings(env="dev", database_url=DEFAULT_DATABASE_URL).database_url == DEFAULT_DATABASE_URL


@pytest.mark.parametrize("password", ["plain-token_1", "p@ss/w:rd#1 +%41?"])
def test_the_database_password_file_replaces_the_default(tmp_path, password):
    from sqlalchemy.engine import make_url

    file = tmp_path / "postgres_password"
    file.write_text(f"{password}\n")
    s = Settings(**{**REAL, "database_url": DEFAULT_DATABASE_URL, "database_password_file": str(file)})
    url = make_url(s.database_url)
    assert (url.username, url.password, url.host, url.port, url.database) == (
        "redcell", password, "db", 5432, "redcell")


def test_a_database_password_in_the_url_beats_the_file(tmp_path):
    file = tmp_path / "postgres_password"
    file.write_text("generated")
    s = Settings(**{**REAL, "database_password_file": str(file)})
    assert s.database_url == DATABASE_URL


@pytest.mark.parametrize(("url", "password", "changed"), [
    ("postgresql+asyncpg://u:p%40ss@h/db", "p@ss", "postgresql+asyncpg://u:n%2Fw@h/db"),
    ("postgresql://u@h/db", "", "postgresql://u:n%2Fw@h/db"),
    ("redis://redis:6379/0", "", "redis://:n%2Fw@redis:6379/0"),
    ("redis://:old@redis:6379/0", "old", "redis://:n%2Fw@redis:6379/0"),
])
def test_url_password_is_read_and_replaced(url, password, changed):
    assert url_password(url) == password
    assert with_url_password(url, "n/w") == changed
