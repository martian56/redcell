"""A code session may mount a project folder, never the host's system, home folders or Docker socket."""

import os

import pytest
from redcell_core.engine import source_folder
from redcell_core.engine.planning.settings import Catalog, start_problems, validate
from redcell_core.engine.source_folder import SourceFolderError, mountable_folder, source_problem


@pytest.fixture(autouse=True)
def _no_local_links(monkeypatch):
    monkeypatch.setattr(source_folder, "realpath", lambda p: p)


@pytest.mark.parametrize("folder", [
    "/", "//", "/.", "/etc", "/etc/", "/etc/ssl", "/proc", "/proc/1/root", "/sys", "/dev", "/boot", "/root", "/home",
    "/home/dev", "/root/.ssh", "/home/dev/.docker/run", "/run", "/run/user/1000", "/var", "/var/run", "/var/lib",
    "/var/lib/docker", "/var/lib/docker/volumes/redcell_redcell_secrets/_data", "/var/run/docker.sock",
    "/srv/docker.sock", "/srv/app/../..", "/srv/../etc", "/srv/app/../../var/run/", "//var/run", "//./pipe",
    "C:\\", "C:/", "c:/Windows", "C:\\Windows\\System32", "C:\\ProgramData\\Docker", "C:\\Users", "C:/Users/dev",
    "C:\\Users\\dev\\.ssh", "C:\\Users\\dev\\app\\..",
])
def test_host_folders_are_refused(folder):
    with pytest.raises(SourceFolderError):
        mountable_folder(folder)


@pytest.mark.parametrize("folder", ["app", "./app", "../app", "redcell_secrets", "~/app", "/srv/app:/etc", "/:/host",
                                    "C:/app:/etc", "/srv/a\nb"])
def test_only_a_full_path_without_mount_options_is_accepted(folder):
    with pytest.raises(SourceFolderError):
        mountable_folder(folder)


@pytest.mark.parametrize(("folder", "mounted"), [
    ("/srv/code/app", "/srv/code/app"),
    (" /srv/code/app ", "/srv/code/app"),
    ("/srv/code/other/../app", "/srv/code/app"),
    ("/home/dev/app", "/home/dev/app"),
    ("/root/app", "/root/app"),
    ("/Users/dev/app", "/Users/dev/app"),
    ("/etcetera/app", "/etcetera/app"),
    ("/var/www/site", "/var/www/site"),
    ("C:\\Users\\dev\\app", "C:\\Users\\dev\\app"),
    ("D:/code/app", "D:/code/app"),
    ("D:\\code\\x\\..\\app", "D:\\code\\app"),
])
def test_project_folders_are_mounted(folder, mounted):
    assert mountable_folder(folder) == mounted


def test_a_link_to_a_host_folder_is_refused(monkeypatch):
    monkeypatch.setattr(source_folder, "realpath", lambda p: "/var/run" if p == "/srv/link" else p)
    with pytest.raises(SourceFolderError):
        mountable_folder("/srv/link")


def test_a_folder_that_holds_a_docker_socket_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(source_folder, "realpath", os.path.abspath)
    assert mountable_folder(str(tmp_path)) == str(tmp_path)
    (tmp_path / "docker.sock").touch()
    with pytest.raises(SourceFolderError):
        mountable_folder(str(tmp_path))


@pytest.mark.parametrize(("kind", "source", "refused"), [
    ("code", "/", True), ("code", "redcell_secrets", True), ("code", "/srv/app", False), ("code", "", False),
    ("code", None, False), ("code", "https://github.com/org/repo", False), ("code", "git@github.com:org/repo", False),
    ("network", "/", False),
])
def test_only_folders_of_code_sessions_are_checked(kind, source, refused):
    assert bool(source_problem(kind, source)) is refused


CATALOG = Catalog(default_model=("moonshot", "kimi-k3"), providers={"moonshot"})


@pytest.mark.parametrize(("changes", "current"), [
    ({"source": "/"}, {"kind": "code", "source": ""}),
    ({"kind": "code"}, {"kind": "network", "source": "/"}),
    ({"kind": "code", "source": "/etc"}, {"kind": "network", "source": ""}),
])
def test_session_changes_that_would_mount_a_host_folder_are_refused(changes, current):
    clean, errors = validate(changes, current, CATALOG)
    assert clean == {}
    assert len(errors) == 1 and "refused" in errors[0]


def test_a_draft_with_a_host_folder_cannot_start():
    snap = {"name": "Review", "kind": "code", "source": "/etc"}
    assert "refused" in start_problems(snap, CATALOG, has_app_file=False)[0]
    assert start_problems({**snap, "source": "/srv/app"}, CATALOG, has_app_file=False) == []


def test_a_repository_written_without_a_scheme_is_not_treated_as_a_folder():
    assert source_problem("code", "github.com/acme/app") is None
