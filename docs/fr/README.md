# sinmonto

*[English version](../../README.md)*

[![tests](https://github.com/RuleLabs/sinmonto/actions/workflows/tests.yml/badge.svg)](https://github.com/RuleLabs/sinmonto/actions/workflows/tests.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](../../pyproject.toml)

Moteur de décision événementiel, explicable et déterministe, en Python pur —
zéro dépendance à l'exécution.

Le nom vient du fon *Sɛ́n mɔto* (« moteur de règle »). Chaque décision porte
une trace expliquant les règles retenues, l'ordre d'évaluation et les valeurs
observées pendant celle-ci.

Usages typiques : garde-fous pour les appels d'outils des agents IA,
politiques de sécurité et d'accès, alertes d'exploitation et d'IoT, règles
d'e-commerce ou de paiement.

**Licence :** open source sous [licence Apache 2.0](../../LICENSE) ; voir
[Licence](#licence).

## Pourquoi

- **Zéro dépendance à l'exécution :** pas d'arbre de dépendances runtime à
  auditer.
- **Explicabilité native :** chaque décision contient un arbre de trace.
- **Effets sous forme de données :** les règles décrivent des objets `Effect` ;
  elles n'effectuent ni appel réseau ni écriture en base. L'application
  exécute les effets séparément.
- **Contexte par entité :** le store de contexte conserve l'état d'une entité
  entre deux évaluations. Les stores par défaut sont en mémoire et non
  persistants.
- **Évaluation déterministe :** mêmes entrées et même ordre d'enregistrement
  des règles donnent les mêmes correspondances, effets, ordre d'évaluation et
  état du contexte. `DecisionTrace.trace_id`, UUID créé à chaque évaluation,
  est exclu de cette garantie.

## Installation

Depuis PyPI :

```bash
python -m pip install sinmonto
```

Ou depuis un clone du dépôt :

```bash
git clone https://github.com/RuleLabs/sinmonto.git
cd sinmonto
python -m pip install .
```

## Exemple

```python
from decimal import Decimal
from uuid import uuid4

from sinmonto import DecisionEngine, Effect, Fact, Field, Signal, rule

engine = DecisionEngine()

@rule(
    name="approve_destructive_commands",
    priority=100,
    condition=(Field("tool") == "shell") & (Field("risk") == "destructive"),
    engine=engine,
)
def require_approval(ctx, fact):
    return Effect(
        "REQUIRE_APPROVAL",
        {"command": fact.payload["command"]},
        "approve_destructive_commands",
    )

engine.compile()

fact = Fact(
    fact_id=uuid4(),
    entity_id="agent_7",
    fact_type="tool_call",
    _payload={"tool": "shell", "command": "rm -rf ./build", "risk": "destructive"},
    timestamp=Decimal("0"),
)
signal = Signal(
    signal_id=uuid4(),
    fact=fact,
    signal_type="tool_call_requested",
    timestamp=Decimal("0"),
)

decision = engine.evaluate(signal)

print(decision.effects)
# (Effect(effect_type='REQUIRE_APPROVAL', payload={'command': 'rm -rf ./build'}, rule_id='approve_destructive_commands'),)

trace = decision.trace.rule_traces[0]
print(trace.condition_tree.description, "->", trace.condition_tree.result)
# AND -> True
```

Le moteur doit être compilé avant l'évaluation. Un signal ultérieur pour
`agent_7` réutilise le contexte de cette entité. La règle ne fait que décrire
la décision : l'application qui fait tourner l'agent applique
`REQUIRE_APPROVAL`, par exemple en demandant l'accord d'un humain avant de
lancer la commande. Voir
[`examples/end_to_end.py`](../../examples/end_to_end.py) pour un scénario plus
complet et [`docs/usage.md`](../usage.md) (en anglais) pour des règles
d'autres domaines.

## Limitations connues

- `RuleTrace.duration_ms` vaut toujours `Decimal("0")` ; le temps d'exécution
  n'est pas mesuré.
- Les conditions `AND`/`OR` chaînées restent imbriquées dans la trace ; la
  logique et le court-circuit fonctionnent.
- Les stores par défaut ne sont pas persistants : `InMemoryContextStore` n'a
  ni plafond ni éviction, et `InMemoryFactStore` conserve au plus `max_facts`
  faits (100 000 par défaut). Ils ne remplacent pas un stockage durable pour
  une production longue durée.
- Une cascade n'est pas une transaction : chaque hop enregistre son propre
  contexte.
- Les fenêtres temporelles, transitions d'état et `engine.replay()` ne sont
  pas inclus dans cette version.
- Les objets mutables opaques imbriqués dans une valeur gelée sont copiés,
  mais pas gelés récursivement par Sinmonto ; évitez de les muter.
- L'encodeur JSON ne sérialise pas les valeurs `set` ou `frozenset`.
- Le contrôle des imports statiques du Core est un test AST ; il ne prouve
  pas l'absence de tout import dynamique ou accès réseau à l'exécution.

La liste complète, chaque limite avec le test qui montre le comportement,
est dans la section 8 de [`docs/fr/core-spec.md`](./core-spec.md).

Voir [`docs/fr/core-spec.md`](./core-spec.md) pour le contrat du Core,
[`docs/fr/production.md`](./production.md) pour l'intégration et les
responsabilités de l'appelant, et
[`docs/fr/benchmarks/latest.md`](./benchmarks/latest.md) pour les performances
mesurées.

## Utiliser sinmonto

Commencez par [`docs/usage.md`](../usage.md) (en anglais) pour intégrer la bibliothèque.
Pour signaler un bug ou suivre le développement du noyau, lisez
[`CONTRIBUTING.md`](CONTRIBUTING.md) et [`AGENTS.md`](../../AGENTS.md).

## Licence

`sinmonto` est open source sous [licence Apache 2.0](../../LICENSE). Vous
pouvez l'utiliser, y compris en production et pour un usage commercial, le
modifier et le redistribuer, sans frais. Si vous le redistribuez, gardez la
licence et la mention de copyright, et signalez les fichiers modifiés. Il est
fourni sans garantie. Copyright 2026 Clarel Gnimadi.

Le projet n'accepte pas de contribution de code : signalez les bugs par issue
(voir [`CONTRIBUTING.md`](CONTRIBUTING.md)) et les failles de sécurité en
privé (voir [`SECURITY.md`](SECURITY.md)). L'usage du nom est décrit dans
[`TRADEMARK.md`](TRADEMARK.md).
