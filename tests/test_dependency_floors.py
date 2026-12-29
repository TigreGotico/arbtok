"""The floors this package declares, and the reason each one is where it is.

A floor is a claim about what the installed dependency can do. It is worth a test
because the claim is invisible at import time: a resolver that satisfies an old floor
gives a package that imports cleanly, reports a healthy version, and quietly does less.
"""
import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DEPENDENCIES = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["dependencies"]


def _floors():
    floors = {}
    for line in DEPENDENCIES:
        match = re.fullmatch(r"([A-Za-z0-9._-]+)(?:\[[a-z]+\])?>=([0-9a-zA-Z.]+)", line)
        if match:
            floors[match.group(1).lower()] = match.group(2)
    return floors


def _as_tuple(version: str):
    """(major, minor, build, alpha); a release with no alpha sorts after every alpha of it."""
    head, _, alpha = version.partition("a")
    parts = [int(p) for p in head.split(".")]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts) + (int(alpha) if alpha else float("inf"),)


def test_the_numtag_floor_reads_monday_before_a_day_number():
    """``spoken_numbers_to_digits`` hands numtag whole sentences. 4.32.0a1 reads the day as
    a number before another one: "يوم الاثنين خمسة مايو" becomes "يوم 2 5 مايو"."""
    assert _as_tuple(_floors()["numtag"]) >= _as_tuple("4.33.0a2")


def test_the_numtag_floor_has_the_hijazi_colloquial_numbers():
    """An older numtag raises UnsupportedFormError for the variant ``colloquial`` of acw."""
    assert _as_tuple(_floors()["numtag"]) >= _as_tuple("5.5.0a1")


def test_the_text2spoken_floor_brings_no_ovos_parser():
    """0.0.2a291 requires ovos-number-parser, and 0.0.2a284 also ovos-date-parser."""
    assert _as_tuple(_floors()["text2spoken"]) >= _as_tuple("0.0.2a292")


def test_every_floor_is_a_floor_and_not_a_pin_or_a_ceiling():
    """Floor pins only: a ceiling here becomes an unsatisfiable install downstream."""
    for line in DEPENDENCIES:
        assert "==" not in line and "<" not in line, line


@pytest.mark.parametrize("package", ["numtag", "chronologia", "orthography2ipa"])
def test_the_floors_that_carry_a_reason_are_still_declared(package):
    """Each of these was floored for a named reason, so a bump must not drop one."""
    assert package in _floors(), f"{package} lost its floor"


def test_every_package_the_code_imports_is_declared():
    """A package the code imports and does not declare arrives only while another
    dependency happens to bring it, and the import breaks when that one stops."""
    import ast
    import importlib.metadata
    import sys

    package = ROOT / "arbtok"
    imported = set()
    for source in package.rglob("*.py"):
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                imported |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                imported.add(node.module.split(".")[0])
    third_party = imported - set(sys.stdlib_module_names) - {"arbtok"}
    declared = {re.split(r"[<>=!~\[ ;]", line)[0].lower().replace("_", "-") for line in DEPENDENCIES}
    distributions = importlib.metadata.packages_distributions()
    undeclared = {module: distributions.get(module) for module in third_party
                  if not {name.lower().replace("_", "-") for name in distributions.get(module, [module])} & declared}
    assert not undeclared, undeclared


def test_the_version_comparison_orders_alphas_before_their_release():
    assert _as_tuple("0.20.4a1") < _as_tuple("0.20.4")
    assert _as_tuple("0.18.5a1") < _as_tuple("0.20.4a1")
    assert _as_tuple("0.20.10a1") > _as_tuple("0.20.9a1")


def test_the_donor_engine_has_the_words_that_the_specs_do_not_hold():
    """The specs of orthography2ipa 12 hold no words. o2i-lexicons has them, and the sounds of stems from 0.15.1a1."""
    assert _as_tuple(_floors()["orthography2ipa"]) >= _as_tuple("12.1.0a2")
    assert _as_tuple(_floors()["o2i-lexicons"]) >= _as_tuple("0.15.1a1")
