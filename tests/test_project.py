"""Tests for project files (microview/project.py): the SQLite store behind a project.

Author: David Libby
"""
import pytest
from PIL import Image

from microview.project import Project, ProjectError, fmt_size, free_path, kind_of


@pytest.fixture
def proj(temp_home):
    """An empty project with its work folder filled."""
    p = Project(temp_home / "job.mvproj", create=True)
    p.restore()
    yield p
    p.close(clear=True)


def picture(path, colour="#335566"):
    Image.new("RGB", (64, 48), colour).save(path)
    return path


def test_new_project_is_empty_and_named_after_its_file(proj):
    assert proj.name == "job"
    assert proj.files() == []
    assert proj.stats() == (0, 0)


def test_settings_and_notes_survive_a_reopen(temp_home):
    path = temp_home / "job.mvproj"
    p = Project(path, create=True)
    p.settings = {"unit": "in", "adj": {"contrast": 1.5}}
    p.set("notes", "first article")
    p.close()
    q = Project(path)
    assert q.settings == {"unit": "in", "adj": {"contrast": 1.5}}
    assert q.get("notes") == "first article"
    q.close()


def test_sync_stores_new_and_changed_files_only(proj):
    picture(proj.work / "a.png")
    assert proj.pending() == 1
    assert proj.sync() == 1
    assert proj.pending() == 0 and proj.sync() == 0       # nothing changed: nothing stored again
    picture(proj.work / "a.png", "#ffffff").touch()
    (proj.work / "sub").mkdir()
    picture(proj.work / "sub" / "b.png")
    assert proj.sync() == 2
    assert {f["name"] for f in proj.files()} == {"a.png", "sub/b.png"}


def test_sync_skips_empty_temporary_and_listed_files(proj):
    (proj.work / "empty.mp4").write_bytes(b"")
    (proj.work / "half.tmp").write_bytes(b"x")
    busy = proj.work / "recording.mp4"
    busy.write_bytes(b"video")
    assert proj.sync({busy}) == 0
    assert proj.sync() == 1                                # the recording is taken once it is no longer skipped


def test_restore_writes_missing_files_back_byte_for_byte(temp_home):
    path = temp_home / "job.mvproj"
    p = Project(path, create=True)
    p.restore()
    data = bytes(range(256)) * 40000                       # about 10 MB, so it spans several chunks
    (p.work / "big.bin").write_bytes(data)
    p.sync()
    p.close(clear=True)
    assert not p.work.exists()
    q = Project(path)
    q.restore()
    assert (q.work / "big.bin").read_bytes() == data
    assert q.pending() == 0                                # a restored file does not count as changed
    q.close(clear=True)


def test_add_copies_files_in_and_never_replaces(proj, temp_home):
    src = picture(temp_home / "part.png")
    assert proj.add([src]) == ["part.png"]
    assert proj.add([src]) == ["part (2).png"]
    assert src.exists()
    assert proj.thumb("part.png")                          # pictures get a preview


def test_export_writes_files_out_without_overwriting(proj, temp_home):
    src = temp_home / "doc.txt"
    src.write_text("hello", "utf-8")
    proj.add([src])
    out = temp_home / "out"
    assert proj.export(["doc.txt"], out) == 1
    assert proj.export(["doc.txt"], out) == 1
    assert sorted(p.name for p in out.iterdir()) == ["doc (2).txt", "doc.txt"]
    assert (out / "doc.txt").read_text("utf-8") == "hello"


def test_delete_removes_from_project_and_work_folder(proj):
    picture(proj.work / "a.png")
    picture(proj.work / "b.png")
    proj.sync()
    assert proj.delete(["a.png"]) == []
    assert [f["name"] for f in proj.files()] == ["b.png"]
    assert not (proj.work / "a.png").exists()
    assert proj.sync() == 0                                # the deleted file does not come back


def test_file_notes(proj):
    picture(proj.work / "a.png")
    proj.sync()
    proj.set_note("a.png", "golden sample")
    assert proj.files()[0]["note"] == "golden sample"


def test_backup_is_a_complete_second_project(proj, temp_home):
    picture(proj.work / "a.png")
    proj.sync()
    proj.settings = {"unit": "mm"}
    proj.backup(temp_home / "copy.mvproj")
    copy = Project(temp_home / "copy.mvproj")
    assert [f["name"] for f in copy.files()] == ["a.png"]
    assert copy.settings == {"unit": "mm"}
    assert copy.work != proj.work                          # each file has its own work folder
    copy.close()


def test_a_file_that_is_not_a_project_is_refused(temp_home):
    bad = temp_home / "notes.mvproj"
    bad.write_text("this is not a database", "utf-8")
    with pytest.raises(ProjectError):
        Project(bad)
    with pytest.raises(ProjectError):
        Project(temp_home / "missing.mvproj")


def test_new_project_does_not_inherit_an_old_work_folder(temp_home):
    path = temp_home / "job.mvproj"
    old = Project(path, create=True)
    old.restore()
    picture(old.work / "old.png")
    old.sync()
    old.close()                                            # as after a crash: the work folder stays
    new = Project(path, create=True)                       # a new project takes the same file name
    new.restore()
    assert not (new.work / "old.png").exists()
    assert new.sync() == 0 and new.files() == []
    new.close(clear=True)


def test_helpers(tmp_path):
    assert (kind_of("a.PNG"), kind_of("b.mp4"), kind_of("c.csv")) == ("Picture", "Video", "Other")
    assert fmt_size(512) == "512 bytes"
    assert fmt_size(1536) == "1.5 KB"
    assert fmt_size(5 * 1024 ** 3) == "5.00 GB"
    (tmp_path / "x.txt").write_text("1")
    assert free_path(tmp_path, "x.txt").name == "x (2).txt"
    assert free_path(tmp_path, "y.txt").name == "y.txt"
