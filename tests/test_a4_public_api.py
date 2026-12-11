"""A4 : instantané public. 0.1 : rc6 + StaleContextError (C1), 39 noms.
0.2 : 45 noms (Truth, FactSchema, FactSchemaError, EngineConfig, HopTrace et
le module public codec)."""

import ast
import re
from pathlib import Path

import sinmonto


# Instantané trié de all-rc6.txt (38 noms), augmenté du nouvel export
# StaleContextError introduit par C1 (0.1.0), puis des six noms de 0.2
# (CHANGELOG.md, section 0.2.0). Toute autre variation demande une décision
# et une mise à jour explicite du changelog.
_EXPECTED_EXPORTS = (
    "AlphaIndex",
    "BackendError",
    "Clock",
    "ClockError",
    "CompositeCondition",
    "ConditionTrace",
    "ContextCorruptionError",
    "ContextStore",
    "Decision",
    "DecisionEngine",
    "DecisionTrace",
    "DuplicateRuleError",
    "Effect",
    "EngineAlreadyCompiledError",
    "EngineConfig",
    "EngineConfigurationError",
    "EngineError",
    "EngineNotCompiledError",
    "EngineRuntimeError",
    "Evaluable",
    "EvaluationContext",
    "EvaluationResult",
    "Fact",
    "FactSchema",
    "FactSchemaError",
    "FactStore",
    "Field",
    "FieldCondition",
    "FrozenContext",
    "HopTrace",
    "InMemoryContextStore",
    "InMemoryFactStore",
    "InvalidConditionError",
    "InvalidEffectError",
    "ManualClock",
    "MaxDerivedDepthExceededError",
    "Rule",
    "RuleEvaluationError",
    "RuleTrace",
    "Signal",
    "StaleContextError",
    "Truth",
    "__version__",
    "codec",
    "rule",
)

# Modules publics : importables par leur chemin (import sinmonto.codec).
_PUBLIC_MODULES = frozenset({"sinmonto.codec"})

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DOCS = (Path("README.md"), Path("docs/fr/README.md"), Path("docs/usage.md"))


def _python_fenced_blocks(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    index = 0
    while index < len(lines):
        if re.match(r"^```\s*(python|py)\s*$", lines[index], re.IGNORECASE):
            start_line = index + 1
            index += 1
            block = []
            while index < len(lines) and not lines[index].startswith("```"):
                block.append(lines[index])
                index += 1
            yield start_line, "\n".join(block)
        index += 1


def test_a4_all_matches_the_versioned_45_name_reference():
    exports = list(sinmonto.__all__)
    assert len(exports) == 45, f"nombre d'exports inattendu : {len(exports)}"
    assert len(exports) == len(set(exports)), "__all__ contient des doublons"
    assert tuple(sorted(exports)) == _EXPECTED_EXPORTS, (
        "__all__ a changé ; comparer le diff à l'instantané rc6 et au changelog"
    )


def test_a4_every_export_can_be_imported_from_the_package_root():
    for name in sinmonto.__all__:
        namespace = {}
        exec(f"from sinmonto import {name}", namespace)
        assert name in namespace, f"export non importable : {name}"
        assert namespace[name] is getattr(sinmonto, name), (
            f"import incohérent pour l'export : {name}"
        )


def test_a4_readme_and_usage_import_only_public_names():
    public = set(sinmonto.__all__)
    for relative_path in _DOCS:
        path = _REPO_ROOT / relative_path
        assert path.is_file(), f"document requis absent : {relative_path}"
        for start_line, code in _python_fenced_blocks(path):
            try:
                tree = ast.parse(code)
            except SyntaxError as exc:
                if "from sinmonto" in code or "import sinmonto." in code:
                    raise AssertionError(
                        f"exemple Python non analysable dans {relative_path}:"
                        f"{start_line}: {exc}"
                    ) from exc
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    if node.module == "sinmonto":
                        for alias in node.names:
                            if alias.name != "*":
                                assert alias.name in public, (
                                    f"{relative_path}:{start_line + node.lineno - 1} "
                                    f"importe un nom hors __all__ : {alias.name}"
                                )
                    elif (node.module and node.module.startswith("sinmonto.")
                          and node.module not in _PUBLIC_MODULES):
                        raise AssertionError(
                            f"{relative_path}:{start_line + node.lineno - 1} "
                            f"importe un sous-module interne : {node.module}"
                        )
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if (alias.name.startswith("sinmonto.")
                                and alias.name not in _PUBLIC_MODULES):
                            raise AssertionError(
                                f"{relative_path}:{start_line + node.lineno - 1} "
                                f"importe un sous-module interne : {alias.name}"
                            )
