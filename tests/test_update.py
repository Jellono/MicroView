"""Tests for the update functions (microview/update.py).

No test uses the network, Git or a real setup program. GitHub is replaced by a function
that returns prepared data, and every file is written below the temporary folder of pytest.

Author: David Libby
"""
import hashlib
import io
import json
import subprocess
import types
import zipfile
from pathlib import Path

import pytest

from microview import update

SETUP_URL = "https://github.com/Jellono/MicroView/releases/download/v1.6.0/MicroView-Setup-1.6.0.exe"


def answer(**changes):
    """The answer of GitHub for release 1.6.0, as a dict. changes replaces keys of it."""
    data = {
        "tag_name": "v1.6.0",
        "html_url": "https://github.com/Jellono/MicroView/releases/tag/v1.6.0",
        "body": "The changes are in CHANGELOG.md.",
        "assets": [{"name": "MicroView-Setup-1.6.0.exe", "size": 5, "digest": "sha256:" + "AB" * 32,
                    "browser_download_url": SETUP_URL}],
    }
    data.update(changes)
    return data


def opener(data):
    """Return a function that stands in for the network: it "opens" any address and gives data."""
    return lambda url: io.BytesIO(data)


def source_zip(path, files, top="MicroView-1.6.0"):
    """Write a ZIP file like the source ZIP of GitHub: all files in one top folder. Returns path."""
    with zipfile.ZipFile(path, "w") as z:
        for name, text in files.items():
            z.writestr(f"{top}/{name}" if top else name, text)
    return path


# ------------------------------------------------------------ versions
@pytest.mark.parametrize("text, numbers", [("1.5.0", (1, 5, 0)), ("v1.6.0", (1, 6, 0)), (" v2 ", (2,)),
                                           ("10.0.12", (10, 0, 12))])
def test_parse_version_reads_numbers_with_and_without_v(text, numbers):
    assert update.parse_version(text) == numbers


@pytest.mark.parametrize("text", ["", "latest", "1.5.0-rc1", "v1..2", "1.5.0; rm"])
def test_parse_version_refuses_text_that_is_not_a_version(text):
    with pytest.raises(ValueError):
        update.parse_version(text)


def test_is_newer_compares_numbers_not_text():
    assert update.is_newer("1.8.10", "1.8.9") and not update.is_newer("1.8.9", "1.8.10")
    assert update.is_newer("1.8.100", "1.8.99") and not update.is_newer("1.8.99", "1.8.100")
    assert update.is_newer("1.10.0", "1.9.0")
    assert update.is_newer("v1.6.0", "1.5.0")
    assert not update.is_newer("1.5.0", "1.5.0")
    assert not update.is_newer("1.5", "1.5.0")
    assert not update.is_newer("1.4.0", "1.5.0")


# ------------------------------------------------------------ the newest release
def test_read_release_takes_the_setup_program_of_the_repository():
    rel = update.read_release(answer())
    assert (rel.version, rel.tag) == ("1.6.0", "v1.6.0")
    assert rel.setup_url == SETUP_URL
    assert (rel.setup_name, rel.setup_size) == ("MicroView-Setup-1.6.0.exe", 5)
    assert rel.setup_sha == "ab" * 32
    assert rel.source_url == "https://github.com/Jellono/MicroView/archive/refs/tags/v1.6.0.zip"
    assert rel.page.endswith("/releases/tag/v1.6.0")


def test_read_release_ignores_addresses_outside_the_repository():
    assets = [{"name": "MicroView-Setup-1.6.0.exe",
               "browser_download_url": "https://example.com/MicroView-Setup-1.6.0.exe"},
              {"name": "notes.txt", "browser_download_url": SETUP_URL}]
    rel = update.read_release(answer(assets=assets, html_url="https://example.com/page"))
    assert rel.setup_url == ""
    assert rel.page == update.RELEASES_PAGE


@pytest.mark.parametrize("data", [None, [], {}, {"tag_name": "nightly"}, {"tag_name": "v1.6.0/../x"}])
def test_read_release_refuses_an_answer_without_a_version(data):
    with pytest.raises(update.UpdateError):
        update.read_release(data)


def test_latest_release_reads_the_answer_of_github():
    seen = []

    def fetch(url):
        seen.append(url)
        return json.dumps(answer()).encode()
    assert update.latest_release(fetch).version == "1.6.0"
    assert seen == ["https://api.github.com/repos/Jellono/MicroView/releases/latest"]


def test_latest_release_reports_an_answer_that_is_not_json():
    with pytest.raises(update.UpdateError):
        update.latest_release(lambda url: b"<html>not json</html>")


# ------------------------------------------------------------ this copy of the app
def test_install_kind_of_the_packed_program():
    assert update.install_kind("anywhere", frozen=True, windows=True) == "installer"
    assert update.install_kind("anywhere", frozen=True, windows=False) == "manual"


def test_install_kind_of_source_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(update.shutil, "which", lambda name: "git")
    assert update.install_kind(tmp_path, frozen=False) == "manual"         # an empty folder
    (tmp_path / "microview").mkdir()
    (tmp_path / "microview" / "__init__.py").write_text("")
    (tmp_path / "pyproject.toml").write_text("")
    assert update.install_kind(tmp_path, frozen=False) == "source"
    (tmp_path / ".git").mkdir()
    assert update.install_kind(tmp_path, frozen=False) == "git"
    monkeypatch.setattr(update.shutil, "which", lambda name: None)         # a clone, but Git is not installed
    assert update.install_kind(tmp_path, frozen=False) == "source"


# ------------------------------------------------------------ download
def test_download_writes_the_file_and_reports_progress(tmp_path):
    data, steps = b"hello", []
    target = update.download(SETUP_URL, tmp_path / "setup.exe", size=5, sha256=hashlib.sha256(data).hexdigest(),
                             progress=lambda n, total: steps.append((n, total)), opener=opener(data))
    assert target.read_bytes() == data
    assert steps[-1] == (5, 5)
    assert not (tmp_path / "setup.exe.part").exists()


@pytest.mark.parametrize("size, sha", [(6, ""), (0, "00" * 32)])
def test_download_removes_a_file_with_the_wrong_size_or_sum(tmp_path, size, sha):
    with pytest.raises(update.UpdateError):
        update.download(SETUP_URL, tmp_path / "setup.exe", size=size, sha256=sha, opener=opener(b"hello"))
    assert list(tmp_path.iterdir()) == []


def test_download_stops_when_the_user_cancels(tmp_path):
    with pytest.raises(update.UpdateCancelled):
        update.download(SETUP_URL, tmp_path / "setup.exe", cancelled=lambda: True, opener=opener(b"hello"))
    assert list(tmp_path.iterdir()) == []


def test_download_refuses_an_address_outside_the_repository(tmp_path):
    def never(url):
        raise AssertionError("the address must not be opened")
    with pytest.raises(update.UpdateError):
        update.download("https://example.com/MicroView-Setup-1.6.0.exe", tmp_path / "setup.exe", opener=never)
    with pytest.raises(update.UpdateError):
        update.download("https://github.com/Other/MicroView/x.exe", tmp_path / "setup.exe", opener=never)


# ------------------------------------------------------------ the three ways to update
def test_installer_command_updates_the_folder_of_the_app():
    cmd = update.installer_command(Path("temp") / "MicroView-Setup-1.6.0.exe", Path("D:/Tools/Micro View"))
    assert cmd[0].endswith("MicroView-Setup-1.6.0.exe")
    assert "/SILENT" in cmd and "/RELAUNCH=1" in cmd
    assert cmd[-1] == f"/DIR={Path('D:/Tools/Micro View')}"


def test_git_update_runs_a_fast_forward_pull_in_the_folder(tmp_path):
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        (tmp_path / "requirements.txt").write_text("numpy\nnew-package\n")
        return types.SimpleNamespace(returncode=0, stdout="Updating 1..2\n", stderr="")
    (tmp_path / "requirements.txt").write_text("numpy\n")
    res = update.git_update(tmp_path, run=run)
    assert calls == [["git", "-C", str(tmp_path), "pull", "--ff-only"]]
    assert res == {"output": "Updating 1..2", "requirements": True}


def test_git_update_reports_what_git_said(tmp_path):
    def refuse(cmd, **kw):
        return types.SimpleNamespace(returncode=1, stdout="", stderr="fatal: Not possible to fast-forward, aborting.")

    def slow(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 180)
    with pytest.raises(update.UpdateError, match="fast-forward"):
        update.git_update(tmp_path, run=refuse)
    with pytest.raises(update.UpdateError):
        update.git_update(tmp_path, run=slow)


def test_apply_source_replaces_and_adds_files_and_deletes_nothing(tmp_path):
    folder = tmp_path / "app"
    (folder / "microview").mkdir(parents=True)
    (folder / "microview" / "__init__.py").write_text("old")
    (folder / "mine.txt").write_text("keep")
    (folder / "requirements.txt").write_text("numpy\n")
    z = source_zip(tmp_path / "s.zip", {"microview/__init__.py": "new", "microview/extra.py": "x = 1",
                                        "docs/guide.html": "<p>", "requirements.txt": "numpy\n"})
    res = update.apply_source(z, folder)
    assert res == {"files": 4, "requirements": False}
    assert (folder / "microview" / "__init__.py").read_text() == "new"
    assert (folder / "microview" / "extra.py").read_text() == "x = 1"
    assert (folder / "docs" / "guide.html").is_file()
    assert (folder / "mine.txt").read_text() == "keep"
    assert not list(folder.rglob("*.new"))


def test_apply_source_tells_when_the_needed_packages_changed(tmp_path):
    folder = tmp_path / "app"
    folder.mkdir()
    (folder / "requirements.txt").write_text("numpy\n")
    z = source_zip(tmp_path / "s.zip", {"microview/__init__.py": "", "requirements.txt": "numpy\nscipy\n"})
    assert update.apply_source(z, folder)["requirements"] is True


def test_apply_source_keeps_a_sample_project_that_the_user_has(tmp_path):
    folder = tmp_path / "app"
    (folder / "Sample Project").mkdir(parents=True)
    (folder / "Sample Project" / "Sample Project.mvproj").write_text("changed by the user")
    z = source_zip(tmp_path / "s.zip", {"microview/__init__.py": "", "Sample Project/Sample Project.mvproj": "new",
                                        "Sample Project/readme.txt": "new"})
    update.apply_source(z, folder)
    assert (folder / "Sample Project" / "Sample Project.mvproj").read_text() == "changed by the user"
    assert (folder / "Sample Project" / "readme.txt").read_text() == "new"


@pytest.mark.parametrize("bad", ["../outside.txt", "sub/../../outside.txt", "C:/outside.txt"])
def test_apply_source_refuses_a_name_that_leaves_the_folder(tmp_path, bad):
    folder = tmp_path / "app"
    folder.mkdir()
    z = source_zip(tmp_path / "s.zip", {"microview/__init__.py": "", bad: "bad"})
    with pytest.raises(update.UpdateError):
        update.apply_source(z, folder)
    assert list(folder.iterdir()) == []                    # nothing was written, also not the good file
    assert not (tmp_path / "outside.txt").exists()


def test_apply_source_refuses_a_zip_that_is_not_micro_view(tmp_path):
    folder = tmp_path / "app"
    folder.mkdir()
    with pytest.raises(update.UpdateError):
        update.apply_source(source_zip(tmp_path / "a.zip", {"readme.txt": "x"}), folder)
    with pytest.raises(update.UpdateError):                # two top folders
        with zipfile.ZipFile(tmp_path / "b.zip", "w") as z:
            z.writestr("one/microview/__init__.py", "")
            z.writestr("two/readme.txt", "")
        update.apply_source(tmp_path / "b.zip", folder)
    (tmp_path / "c.zip").write_bytes(b"this is not a zip file")
    with pytest.raises(update.UpdateError):
        update.apply_source(tmp_path / "c.zip", folder)
    assert list(folder.iterdir()) == []


def test_restart_command_starts_the_package_from_its_folder():
    cmd, folder = update.restart_command()
    assert cmd[1:] == ["-m", "microview"]
    assert Path(folder) == update.paths.PROGRAM_DIR
