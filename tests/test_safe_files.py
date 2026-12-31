"""Tests for files from other people: projects, pictures, settings and reports with wrong content.

Author: David Libby
"""
import csv
import math
import os
import re
import types
from pathlib import Path

import pytest
from PIL import Image

from microview import analysis, pictures
from microview.project import Project, ProjectError, clean_name

app = pytest.importorskip("microview.app")
ROOT = Path(__file__).resolve().parent.parent


def crafted(home, *names):
    """Make a project whose files have these names in the database. Returns its path."""
    p = Project(home / "crafted.mvproj", create=True)
    p.restore()
    (p.work / "x.txt").write_text("data")
    p.sync()
    with p.db:
        p.db.execute("DELETE FROM files")
        for n in names:
            p.db.execute("INSERT INTO files (name, kind, size, mtime, added) VALUES (?, 'Other', 4, 5, '')", (n,))
            p.db.execute("INSERT INTO chunks SELECT max(id), 0, ? FROM files", (b"data",))
    p.close(clear=True)
    return p.path


# ---- file names
@pytest.mark.parametrize("name", ["a.png", "sub/a (2).png", "Größe 10.png", "..a.png", ".hidden", "a..b",
                                  "console.txt"])
def test_a_normal_name_stays(name):
    assert clean_name(name, windows=True) == clean_name(name, windows=False) == name


@pytest.mark.parametrize("name, safe", [
    ("../../x.txt", "x.txt"), ("/etc/x", "etc/x"), ("a/../../x", "a/x"), ("..", "file"), ("", "file"), ("a//b", "a/b"),
    ("a\nb", "a_b")])
def test_an_unsafe_name_becomes_safe_on_each_system(name, safe):
    assert clean_name(name, windows=True) == clean_name(name, windows=False) == safe


@pytest.mark.parametrize("name, safe", [
    ("..\\..\\x.txt", "x.txt"), ("C:\\x.txt", "C_/x.txt"), ("C:x.txt", "C_x.txt"),
    ("\\\\host\\share\\x", "host/share/x"),
    ("a.png:stream", "a.png_stream"), ("nul.txt", "_nul.txt"), ("COM1", "_COM1"), ("x/con", "x/_con"), (".. /x", "x"),
    ("...", "file"), ("x.txt. ", "x.txt")])
def test_a_name_that_is_unsafe_on_windows(name, safe):
    assert clean_name(name, windows=True) == safe == clean_name(safe, windows=True)


def test_a_project_cannot_write_or_delete_outside_its_folder(temp_home):
    victim = temp_home / "victim.txt"
    victim.write_text("mine")
    up = "../" * 12 + victim.relative_to(victim.anchor).as_posix()
    p = Project(crafted(temp_home, "../new.txt", str(victim), up))
    p.restore()
    names = [f["name"] for f in p.files()]
    assert len(names) == 3 and all(clean_name(n) == n for n in names)
    assert not (p.work.parent / "new.txt").exists()
    out = temp_home / "out"
    out.mkdir()
    p.export(names, out)
    assert not (temp_home / "new.txt").exists()
    assert p.delete(names) == [] and p.files() == []
    assert victim.read_text() == "mine"
    p.close(clear=True)


def test_two_unsafe_names_do_not_become_one_file(temp_home):
    p = Project(crafted(temp_home, "../a.txt", "a.txt", "../../a.txt"))
    assert sorted(f["name"] for f in p.files()) == ["a (2).txt", "a (3).txt", "a.txt"]
    p.close()


def test_the_functions_refuse_an_unsafe_name(temp_home):
    p = Project(crafted(temp_home))
    for call in (lambda: p.delete(["../x"]), lambda: p.export(["../x"], temp_home)):
        with pytest.raises(ProjectError):
            call()
    p.close()


# ---- pictures
def test_only_the_picture_types_of_the_app_open(tmp_path):
    for ext in ("png", "jpg", "bmp", "tif", "webp", "gif"):
        Image.new("RGB", (8, 6)).save(tmp_path / f"a.{ext}")
        with pictures.open_picture(tmp_path / f"a.{ext}") as im:
            assert im.size == (8, 6)
    Image.new("RGB", (8, 6)).save(tmp_path / "x.ppm")
    os.replace(tmp_path / "x.ppm", tmp_path / "x.png")        # a different type with the name of a PNG file
    with pytest.raises(OSError), pictures.open_picture(tmp_path / "x.png"):
        pass


def test_a_picture_that_is_too_large_does_not_stop_the_sync(temp_home, monkeypatch):
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)       # Pillow refuses more than two times this number
    p = Project(temp_home / "job.mvproj", create=True)
    p.restore()
    Image.new("RGB", (50, 50)).save(p.work / "a large.png")
    (p.work / "b damaged.png").write_bytes(b"\x89PNG\r\n\x1a\nrubbish")
    (p.work / "c.txt").write_text("text")
    assert p.sync() == 3 and p.thumb("a large.png") is None
    with pytest.raises(OSError):
        app.load_image(p.work / "a large.png")
    p.close(clear=True)


# ---- settings
def defaults():
    """The settings that the app starts with, without a settings file."""
    return dict(adj=dict(app.DEFAULT_ADJ), orient=[0, False], unit="mm", cals={}, cal="", fmt="png", color="#ffd23f",
                show=dict(grid=False, cross=False, bar=True), lens=0.0, alarm=2.0, res="1920x1080", burn=True)


@pytest.mark.parametrize("bad", [
    {"adj": {"contrast": "x", "gamma": None, "wb": [1, "a", 1], "mode": ["x"], "peaking": 3}}, {"adj": 5},
    {"adj": {"contrast": math.nan, "gamma": True, "wb": [1, 1]}}, {"orient": []}, {"orient": ["a", "b"]},
    {"orient": [9, False]}, {"unit": "ell"}, {"fmt": "../x"}, {"color": "red;"}, {"show": {"grid": "yes"}},
    {"lens": math.inf}, {"alarm": "2"}, {"res": "big"}, {"cals": {"A": 1, "B": {"mm_per_px": "x", "res": "1x1"}}},
    {"cals": {"C": {"mm_per_px": 0.1}, "D": {"mm_per_px": -1, "res": "64x48"}}}])
def test_a_wrong_setting_keeps_the_value_in_use(bad):
    cfg = defaults()
    app.merge_settings(cfg, bad)
    assert cfg == defaults()


def test_good_settings_come_in_and_a_slider_value_stays_on_the_slider():
    good = {"adj": {"contrast": 2, "gamma": 99.0, "wb": [1.2, 1, 0.8], "mode": "Edges", "peaking": True}, "lens": 1,
            "orient": [3, True], "show": {"grid": True}, "color": "#FFFFFF", "res": "1600x1200", "unit": "µm",
            "cals": {"A": {"mm_per_px": 0.01, "res": "64x48", "camera": None}}, "cal": "A", "fmt": "jpg"}
    cfg = defaults()
    app.merge_settings(cfg, good)
    assert cfg["adj"] == app.DEFAULT_ADJ | {"contrast": 2.0, "gamma": 3.0, "wb": [1.2, 1.0, 0.8], "mode": "Edges",
                                            "peaking": True}
    assert cfg["show"] == dict(grid=True, cross=False, bar=True)
    assert {k: cfg[k] for k in ("orient", "color", "res", "unit", "cals", "cal", "fmt", "lens")} == \
           {k: good[k] for k in ("orient", "color", "res", "unit", "cals", "cal", "fmt", "lens")}


def test_the_default_values_pass_their_own_check():
    assert app.checked_setting("adj", dict(app.DEFAULT_ADJ), dict(app.DEFAULT_ADJ)) == app.DEFAULT_ADJ
    assert set(app.ADJ_RANGES) == {k for k, v in app.DEFAULT_ADJ.items() if isinstance(v, float)}


# ---- opening a file of a project
@pytest.mark.parametrize("name, asks", [("run.exe", True), ("page.html", True), ("x", True), ("a.pdf.lnk", True),
                                        ("a.pdf", False), ("film.MP4", False)])
def test_a_file_that_can_be_a_program_opens_only_after_a_yes(monkeypatch, name, asks):
    asked, opened = [], []
    monkeypatch.setattr(app.messagebox, "askyesno", lambda *a, **k: asked.append(k["default"]))     # the answer is No
    monkeypatch.setattr(app.paths, "open_path", opened.append)
    window = types.SimpleNamespace(project=types.SimpleNamespace(work=Path("w")), ask_parent=lambda: None,
                                   record=lambda *a: None, say=lambda *a: None)
    app.App.project_open_file(window, name)
    assert (asked, opened) == ((["no"], []) if asks else ([], [Path("w") / name]))


# ---- reports
@pytest.mark.parametrize("name", ["//host/x.png", "\\\\host\\x.png", "../x.png", "C:x.png", "http://host/x.png", "..",
                                  "", None])
def test_a_report_reads_no_picture_from_another_place(tmp_path, name):
    assert analysis.report_picture(name) == ""
    with open(tmp_path / "inspection_log.csv", "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerows([["time", "part", "result", "notes", "picture"], ["t", "p", "PASS", "", name],
                                  ["t", "short"]])
    page = app.App.write_report(tmp_path).read_text("utf-8")
    assert "host" not in page and page.count('src=""') == 2
    rows = [dict(time="t", part="p", result="PASS", notes="", picture=name)]
    assert analysis.pdf_report(rows, tmp_path, tmp_path / "r.pdf") == 1


def test_a_normal_picture_name_stays_in_the_report():
    assert analysis.report_picture("2026-12-30_09-04-31-207_R5 ü.png") == "2026-12-30_09-04-31-207_R5 ü.png"


# ---- updates and the build
@pytest.mark.parametrize("url, sha, starts", [("u", "ab", True), ("u", "", False), ("", "", False)])
def test_a_setup_program_without_a_checksum_is_not_used(monkeypatch, url, sha, starts):
    done = []
    monkeypatch.setattr(app.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(app.messagebox, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(app.update_module, "install_kind", lambda: "installer")
    monkeypatch.setattr(app.paths, "open_path", lambda page: done.append("page"))
    rel = app.update_module.Release(version="9.0.0", tag="v9.0.0", setup_url=url, setup_sha=sha)
    window = types.SimpleNamespace(new_release=rel, update_busy=False, root=None,
                                   update_download=lambda *a: done.append("setup"))
    app.App.offer_update(window)
    assert done == ["setup" if starts else "page"]


def test_the_build_uses_fixed_files():
    for path in (ROOT / ".github" / "workflows").glob("*.yml"):
        for used in re.findall(r"uses: (\S+)", path.read_text("utf-8")):
            assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", used), used
        # A command with ": " or " #" on the line of "run:" makes the file invalid or cuts the command.
        # GitHub then starts no job, and the other checks stay green. Such a command needs "run: |".
        for command in re.findall(r"^ *(?:- )?run: (.+)$", path.read_text("utf-8"), re.M):
            assert ": " not in command and " #" not in command, f"{path.name}: {command}"
    build = (ROOT / "packaging" / "requirements-build.txt").read_text("utf-8")
    assert len(re.findall(r"^[\w-]+==\S+ ", build, re.M)) == len(re.findall(r"--hash=sha256:[0-9a-f]{64}", build)) >= 9
    needed = re.findall(r"^[\w-]+", (ROOT / "requirements.txt").read_text("utf-8"), re.M)
    assert all(re.search(rf"^{n}==", build, re.M) for n in needed)
