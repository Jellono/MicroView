"""Tests for the wiki generator in tools/make_wiki.py. They use no network.

Author: David Libby
"""
import importlib.util
import re
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("make_wiki", ROOT / "tools" / "make_wiki.py")
wiki = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wiki)


@pytest.fixture(scope="module")
def pages():
    return wiki.build()


@pytest.fixture
def copy(tmp_path):
    """The files that the wiki comes from, in a folder where a test can change them."""
    for f in ("README.md", "CONTRIBUTING.md", "LICENSE", "docs", "calibration", "Sample Project"):
        if (ROOT / f).is_dir():
            shutil.copytree(ROOT / f, tmp_path / f, ignore=shutil.ignore_patterns("*.mvproj"))
        else:
            shutil.copy(ROOT / f, tmp_path / f)
    return tmp_path


def change(folder, old, new, file="docs/manual/README.md"):
    p = folder / file
    text = p.read_text("utf-8")
    assert old in text
    p.write_text(text.replace(old, new, 1), "utf-8")


def test_each_numbered_section_is_a_page(pages):
    numbered = re.findall(r"^## \d+\. ", (ROOT / wiki.MANUAL).read_text("utf-8"), re.M)
    extra = {"Home.md", "Requirements.md", "Development.md", "_Sidebar.md", "_Footer.md"}
    assert extra <= set(pages) and len(pages) == len(numbered) + len(extra)


def test_each_page_is_in_the_sidebar_and_on_the_home_page(pages):
    for name in pages:
        if name not in ("Home.md", "_Sidebar.md", "_Footer.md"):
            assert f"({name[:-3]})" in pages["_Sidebar.md"] and f"({name[:-3]})" in pages["Home.md"]


def test_all_links_and_pictures_work(pages):
    assert wiki.check(pages) == []


def test_the_check_finds_wrong_links():
    bad = {"A.md": "## One\n[x](B) [y](#two) [z](A#one) ![p](" + wiki.RAW + "/docs/no.png) `[c](none)`"}
    assert len(wiki.check(bad)) == 3


def test_headings_go_up_one_level_but_code_stays(pages):
    assert not re.search(r"^#{1,6} \d+\. ", pages["Calibrate.md"], re.M)
    assert re.search(r"^## Calibrate with a ruler", pages["Calibrate.md"], re.M)
    assert wiki.heading_up("### A\n```\n### b\n```\n#### C") == "## A\n```\n### b\n```\n### C"


def test_links_between_sections_and_files():
    links = wiki.Links(ROOT)
    links.add(wiki.MANUAL, "5-calibrate", "Calibrate")
    text = "[a](#5-calibrate) ![b](../img/tip.png) [c](../../calibration) [d](https://x.org/a) `[e](#no)`"
    assert links.convert(text, wiki.MANUAL) == (
        f"[a](Calibrate) ![b]({wiki.RAW}/docs/img/tip.png) [c]({wiki.REPO}/tree/main/calibration) "
        "[d](https://x.org/a) `[e](#no)`")


@pytest.mark.parametrize("link", ["#no-such-heading", "../img/none.png", "../../../outside.md"])
def test_a_wrong_link_in_the_manual_is_an_error(copy, link):
    change(copy, "](#5-calibrate)", f"]({link})")
    change(copy, "See [Calibrate](#5-calibrate)", f"See [Calibrate]({link})")
    with pytest.raises(wiki.WikiError, match="does not exist"):
        wiki.build(copy)


def test_a_new_section_gets_a_page_without_a_change_of_the_script(copy):
    change(copy, "## 12. Themes", "## 12. Work with a stage\n\n### Move it\n\nText.\n\n---\n\n## 13. Themes")
    pages = wiki.build(copy)
    assert pages["Work-with-a-Stage.md"] == (
        "## Move it\n\nText.\n\n---\n\n[← File Locations](File-Locations) | [Home](Home) | [Themes →](Themes)\n")
    assert "| [Work with a Stage](Work-with-a-Stage) | Move it |" in pages["Home.md"]


def test_the_script_writes_the_pages_and_keeps_other_files(tmp_path, capsys):
    (tmp_path / "Old.md").write_text("mine")
    assert wiki.main([str(tmp_path)]) == 0
    assert (tmp_path / "Home.md").is_file() and (tmp_path / "Old.md").read_text() == "mine"
    assert "Old.md" in capsys.readouterr().out
    assert wiki.main([str(tmp_path)]) == 0
    assert " 0 changed" in capsys.readouterr().out
    assert wiki.main([]) == 2
