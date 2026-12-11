"""A3 : fingerprint versionné, rejoué dans des processus isolés.

Référence 0.2 : la logique à trois valeurs change les décisions de la sonde
(455 effets au lieu de 563 en 0.1 : une comparaison d'ordre entre un texte
et un nombre est désormais inconnue au lieu de fausse, et NOT(inconnu)
reste inconnu au lieu de vrai) ; trace_id, déterministe, fait partie de la
sortie."""

import os
import subprocess
import sys
from pathlib import Path


_REPO_ROOT = Path(__file__).resolve().parents[1]
_PROBE = Path(__file__).with_name("a3_probe.py")
_EXPECTED = (
    "a5276fcdb3e14ac3cbbb08c1bdd620b36067db0decf450105a33eba03fcd7f00 "
    "1590031 octets, 455 effets, 2160 traces de hop>0, 2960 inconnues"
)


def test_a3_fingerprint_is_identical_for_versioned_hash_seeds():
    outputs = []
    for seed in ("0", "1", "12345"):
        env = os.environ.copy()
        env["PYTHONHASHSEED"] = seed
        completed = subprocess.run(
            [sys.executable, str(_PROBE)],
            cwd=_REPO_ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        assert completed.returncode == 0, (
            f"sonde A3 échouée pour PYTHONHASHSEED={seed}: "
            f"{completed.stderr[-2000:]}"
        )
        output = completed.stdout.strip()
        assert output == _EXPECTED, (
            f"référence A3 changée pour PYTHONHASHSEED={seed}: {output!r}"
        )
        outputs.append(output)
    assert len(set(outputs)) == 1, "les sorties A3 diffèrent entre les graines"


# --- Contexte decimal du thread (trouvé pendant la 0.2) -----------------------
#
# str(Decimal) suit getcontext().capitals : avec capitals = 0, un Decimal en
# notation exponentielle s'écrivait « 1e+3 » au lieu de « 1E+3 ». L'empreinte,
# le trace_id, les descriptions de trace et l'encodage canonique changeaient
# alors pour des entrées identiques, et decode() refusait un texte canonique.

import decimal  # noqa: E402
import uuid  # noqa: E402
from decimal import Decimal  # noqa: E402

from sinmonto import DecisionEngine, Effect, Fact, Field, ManualClock, Rule, Signal, codec  # noqa: E402


def _decimal_heavy_run():
    engine = DecisionEngine(clock=ManualClock(Decimal("1E+9")))
    engine.add_rule(Rule(
        "big", condition=(Field("x") > Decimal("1E+3")) & Field("y").in_(
            (Decimal("2.5E-7"), Decimal("-0E+2"))),
        action=lambda ctx, f: [Effect("hit", {"x": f.payload["x"]}, "big"),
                               {"last": f.payload["x"], "y": f.payload["y"]}]))
    engine.compile()
    out = [engine.fingerprint]
    for i in range(3):
        fact = Fact(uuid.UUID(int=i + 1), "e", "t",
                    {"x": (Decimal("2E+3"), Decimal("2.001E+3"), Decimal("2002"))[i],
                     "y": Decimal("2.5E-7")}, Decimal("1E+9"))
        decision = engine.evaluate(Signal(uuid.UUID(int=100 + i), fact, "t", Decimal("1E+9")))
        trace = decision.trace
        out.append(str(trace.trace_id))
        out.extend(rt.condition_tree.description for rt in trace.rule_traces)
        out.extend(c.description for rt in trace.rule_traces for c in rt.condition_tree.children)
        out.append(codec.encode(decision.effects[0].payload))
    context = engine._context_store.get_latest("e")
    out.append(codec.encode(context.values))
    return out


def test_outputs_do_not_depend_on_the_decimal_context_of_the_thread():
    expected = _decimal_heavy_run()
    assert "Decimal('1E+3')" in " ".join(expected)
    with decimal.localcontext() as ctx:
        ctx.capitals = 0
        ctx.prec = 2
        ctx.rounding = decimal.ROUND_DOWN
        ctx.clear_traps()
        got = _decimal_heavy_run()
        assert codec.decode(expected[-1]) == codec.decode(got[-1])
    assert got == expected
