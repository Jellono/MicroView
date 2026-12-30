"""Tests for the rules of the code that ruff does not check, and for the help topics of F1.

Author: David Libby
"""
import ast
import re
from pathlib import Path

import pytest

pytest.importorskip("cv2")

from microview import help as help_module  # noqa: E402  (must come after the check for OpenCV)

ROOT = Path(__file__).resolve().parent.parent
FILES = sorted([*ROOT.glob("microview/*.py"), *ROOT.glob("tools/*.py"), ROOT / "microview.pyw"])
COLOUR = re.compile(r"#[0-9a-fA-F]{6}\b")


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_each_function_and_class_has_a_docstring(path):
    """ruff does not look at a function inside a function. This test does."""
    tree = ast.parse(path.read_text("utf-8"))
    kinds = ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef
    assert [f"{n.name}, line {n.lineno}" for n in ast.walk(tree)
            if isinstance(n, kinds) and not ast.get_docstring(n)] == []


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_no_colour_value_inside_a_function(path):
    """A colour has a name: a role of the theme, or a constant at the top level of a file."""
    found = []
    for f in ast.walk(ast.parse(path.read_text("utf-8"))):
        if isinstance(f, ast.FunctionDef):
            body = f.body[1:] if ast.get_docstring(f) else f.body       # a docstring can show an example
            docs = {id(g.body[0].value) for g in ast.walk(f) if isinstance(g, ast.FunctionDef) and ast.get_docstring(g)}
            found += [f"{n.value[:40]}, line {n.lineno}" for part in body for n in ast.walk(part)
                      if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs
                      and COLOUR.search(n.value)]
    assert found == []


def test_each_control_has_a_section_in_the_guide():
    """F1 opens the guide at the section of a control. Without the section it opens at the top."""
    ids = set(re.findall(r'id="([^"]+)"', help_module.GUIDE.read_text("utf-8")))
    assert [k for k in help_module.TIPS if help_module.anchor(k) not in ids] == []


def test_each_step_of_the_tour_points_at_a_control_with_a_tip():
    assert [step[1] for step in help_module.TOUR if step[1] != "canvas" and step[1] not in help_module.TIPS] == []
