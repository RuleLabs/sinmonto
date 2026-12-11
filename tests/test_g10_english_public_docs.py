"""Test G10 : la documentation publique est en anglais, avec une version française.

Décision de Clarel (2026-12-05, produit international) : README, contrat du
Core, guide de production, benchmark, changelog et fichiers du dépôt en
anglais ; versions françaises dans docs/fr/. La sortie du runner de tests,
de l'exemple et des scripts est aussi en anglais.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_FRENCH = re.compile(r"[éèêëàâùûçôîïœÉÈÊÀÂÇÔ]")
_FRENCH_LINK = re.compile(r"\*\[Version française\]\([^)]*\)\*")

# Document anglais -> version française.
_PAIRS = {
    "README.md": "docs/fr/README.md",
    "CHANGELOG.md": "docs/fr/CHANGELOG.md",
    "CONTRIBUTING.md": "docs/fr/CONTRIBUTING.md",
    "SECURITY.md": "docs/fr/SECURITY.md",
    "TRADEMARK.md": "docs/fr/TRADEMARK.md",
    "docs/core-spec.md": "docs/fr/core-spec.md",
    "docs/codec-format.md": "docs/fr/codec-format.md",
    "docs/migration-0.2.md": "docs/fr/migration-0.2.md",
    "docs/production.md": "docs/fr/production.md",
    "docs/benchmarks/latest.md": "docs/fr/benchmarks/latest.md",
}
_ENGLISH_ONLY = (
    "AGENTS.md",
    "docs/usage.md",
    "examples/end_to_end.py",
    "scripts/test_all.sh",
    "pyproject.toml",
)
# Tous les fichiers de .github/ (modèles, workflows), sans liste à tenir à jour.
_GITHUB_FILES = tuple(
    path.relative_to(_ROOT).as_posix()
    for path in sorted((_ROOT / ".github").rglob("*")) if path.is_file()
)


def _french_lines(path: Path) -> list[str]:
    hits = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if _FRENCH.search(_FRENCH_LINK.sub("", line)):
            hits.append(f"{path.relative_to(_ROOT)}:{number}: {line.strip()[:70]}")
    return hits


def test_g10_english_documents_have_no_french() -> None:
    problems: list[str] = []
    assert ".github/workflows/publish.yml" in _GITHUB_FILES, _GITHUB_FILES
    for name in (*_PAIRS, *_ENGLISH_ONLY, *_GITHUB_FILES):
        problems += _french_lines(_ROOT / name)
    assert not problems, problems


def test_g10_each_english_document_has_a_french_version() -> None:
    for english, french in _PAIRS.items():
        text = (_ROOT / french).read_text(encoding="utf-8")
        assert _FRENCH.search(text), f"{french} should be the French version of {english}"
        english_text = (_ROOT / english).read_text(encoding="utf-8")
        assert english_text.count("\n## ") == text.count("\n## "), (english, french)


def test_g10_benchmark_versions_report_the_same_figures() -> None:
    english = (_ROOT / "docs/benchmarks/latest.md").read_text(encoding="utf-8").splitlines()
    french = (_ROOT / "docs/fr/benchmarks/latest.md").read_text(encoding="utf-8").splitlines()

    def rows(lines: list[str], french_format: bool) -> list[list[str]]:
        out = []
        for line in lines:
            if not line.startswith("|") or line.startswith("|-"):
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            if not re.match(r"[\d`]", cells[0]):
                continue
            if french_format:
                cells = [c.replace(" ", "").replace(",", ".").replace("Kio", "KiB")
                         for c in cells]
            else:
                cells = [re.sub(r"(?<=\d),(?=\d{3})", "", c) for c in cells]
            out.append(cells)
        return out

    english_rows, french_rows = rows(english, False), rows(french, True)
    assert english_rows and english_rows == french_rows


def test_g10_runner_example_and_scripts_print_english() -> None:
    sources = [_ROOT / "tests/run_all.py", *sorted((_ROOT / "examples").glob("*.py")),
               *sorted((_ROOT / "scripts").glob("*.py"))]
    problems: list[str] = []
    for source in sources:
        tree = ast.parse(source.read_text(encoding="utf-8"))
        docstrings = {
            id(node.body[0].value)
            for node in ast.walk(tree)
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
            and node.body and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
        }
        for node in ast.walk(tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and id(node) not in docstrings and _FRENCH.search(node.value)):
                problems.append(f"{source.name}:{node.lineno}: {node.value[:60]!r}")
    shell = (_ROOT / "scripts/test_all.sh").read_text(encoding="utf-8")
    problems += [line for line in shell.splitlines()
                 if line.lstrip().startswith("echo") and _FRENCH.search(line)]
    assert not problems, problems
