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
