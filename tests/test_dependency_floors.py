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
        match = re.fullmatch(r"([A-Za-z0-9._-]+)>=([0-9a-zA-Z.]+)", line)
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


def test_the_number_parser_floor_speaks_a_lects_cardinals():
    """``dialect_numbers`` asks the parser for a lect's own number words under the lect's
    ISO 639-3 code, and 0.21.0a1 is the release that has them. An older parser answers
    ``lang="acw"`` with the literary words and raises nothing, so the flag reads as on
    and changes no word."""
    assert _as_tuple(_floors()["ovos-number-parser"]) >= _as_tuple("0.21.0a1")


def test_the_numtag_floor_reads_monday_before_a_day_number():
    """``spoken_numbers_to_digits`` hands numtag whole sentences. 4.32.0a1 reads the day as
    a number before another one: "يوم الاثنين خمسة مايو" becomes "يوم 2 5 مايو"."""
    assert _as_tuple(_floors()["numtag"]) >= _as_tuple("4.33.0a2")


def test_the_ovos_utils_floor_does_not_cap_rich():
    """0.15.1a1 through 0.15.3a3 declare ``rich>=13.7,<14.dev0``, and arbtok imports rich
    nowhere, so that cap reaches an installing environment through this dependency alone.
    A floor those releases satisfy lets a resolve produce an environment that cannot hold
    rich 14 or 15, and whether it does depends on what else constrains ovos-utils rather
    than on anything arbtok declares."""
    assert _as_tuple(_floors()["ovos-utils"]) >= _as_tuple("0.15.4a1")


def test_every_floor_is_a_floor_and_not_a_pin_or_a_ceiling():
    """Floor pins only: a ceiling here becomes an unsatisfiable install downstream."""
    for line in DEPENDENCIES:
        assert "==" not in line and "<" not in line, line


@pytest.mark.parametrize("package", ["ovos-number-parser", "numtag", "orthography2ipa", "ovos-utils", "ovos-config"])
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
