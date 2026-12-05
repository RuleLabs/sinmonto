"""A3 : fingerprint versionné, rejoué dans des processus isolés."""

import os
import subprocess
import sys
from pathlib import Path


_REPO_ROOT = Path(__file__).resolve().parents[1]
_PROBE = Path(__file__).with_name("a3_probe.py")
_EXPECTED = (
    "4f8f64155a8681bb12f57052832cbacacefa67c71b103280e54b37f6ae497433 "
    "681494 octets, 563 effets, 2160 traces de hop>0"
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
