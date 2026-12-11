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
- **Explicabilité native :** chaque décision contient un arbre de trace,
  avec les valeurs observées, plutôt qu'un journal ajouté après coup.
- **Logique honnête :** une question sans réponse (un champ absent, un NaN,
  des valeurs qu'on ne peut pas comparer) vaut `UNKNOWN`, jamais faux en
  silence. Une règle ne se déclenche que si sa condition vaut `TRUE`, et la
  décision dit quand une règle n'a pas pu être tranchée.
- **Effets sous forme de données :** les règles décrivent des objets `Effect` ;
  elles n'effectuent ni appel réseau ni écriture en base. L'application
  exécute les effets séparément.
- **Contexte par entité, enregistré de façon atomique :** le store de
  contexte conserve l'état d'une entité d'une évaluation à l'autre ; une
  évaluation enregistre une nouvelle version par entité touchée, toutes d'un
  coup ou aucune. Les stores par défaut sont en mémoire et non persistants.
- **Évaluation déterministe :** mêmes entrées et même ordre d'enregistrement
  des règles donnent les mêmes déclenchements, effets, ordre d'évaluation,
  contextes, traces et `trace_id`, quelle que soit la graine de hachage ou la
  plateforme.
- **Valeurs exactes :** un ensemble fermé de types de valeurs, comparées
  exactement, avec un encodage texte canonique (`sinmonto.codec`).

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
    on="tool_call",
    condition=(Field("tool") == "shell") & (Field("risk") == "destructive"),
    emits=["REQUIRE_APPROVAL"],
    engine=engine,
)
def require_approval(ctx, fact):
    return Effect(
        "REQUIRE_APPROVAL",
        {"command": fact.payload["command"]},
        "approve_destructive_commands",
    )

engine.compile()

def tool_call(payload):
    fact = Fact(
        fact_id=uuid4(),
        entity_id="agent_7",
        fact_type="tool_call",
        _payload=payload,
        timestamp=Decimal("0"),
    )
    return Signal(
        signal_id=uuid4(),
        fact=fact,
        signal_type="tool_call_requested",
        timestamp=Decimal("0"),
    )

decision = engine.evaluate(
    tool_call({"tool": "shell", "command": "rm -rf ./build", "risk": "destructive"})
)
print([effect.effect_type for effect in decision.effects])
# ['REQUIRE_APPROVAL']

trace = decision.trace.rule_traces[0]
print(trace.outcome, "|", trace.condition_tree.description, "->", trace.condition_tree.truth.value)
# matched | AND -> true

decision = engine.evaluate(tool_call({"tool": "shell", "command": "ls"}))
print(decision.effects, decision.has_unknowns)
# () True
print(decision.unknown_rules[0].condition_tree.children[1].detail)
# field 'risk' is missing
```

Le moteur doit être compilé avant l'évaluation. Un signal ultérieur pour
`agent_7` réutilise le contexte de cette entité. La règle ne fait que décrire
la décision : l'application qui fait tourner l'agent applique
`REQUIRE_APPROVAL`, par exemple en demandant l'accord d'un humain avant de
lancer la commande.

Le second appel ne porte pas de champ `risk` : la règle ne peut pas être
tranchée, elle ne se déclenche donc pas, et la décision le signale. Un
garde-fou qui doit échouer fermé traite
`decision.has_errors or decision.has_unknowns` comme un refus. Voir
[`examples/end_to_end.py`](../../examples/end_to_end.py) pour un scénario plus
complet et [`docs/usage.md`](../usage.md) (en anglais) pour des règles
d'autres domaines.

## Définitions et frontières de confiance

- Les actions des règles sont du code de confiance, exécuté dans le
  processus du moteur : le Core ne les isole pas. L'isolation de processus,
  comme dans `sinmonto-mcp`, est la frontière contre du code hostile.
- Les stores par défaut ne sont pas persistants : `InMemoryContextStore`
  n'évince jamais un contexte (en évincer un ferait repartir son entité en
  version 1), et `InMemoryFactStore` conserve au plus `max_facts` faits
  (100 000 par défaut). Le stockage durable revient aux adaptateurs comme
  `sinmonto-sqlite`.
- Le store de faits est le journal des faits évalués ; il ne fait pas partie
  de l'enregistrement atomique des contextes.
- Fenêtres temporelles, machines à états et `engine.replay()` ne font pas
  partie de cette version.

La section 9 de [`docs/fr/core-spec.md`](./core-spec.md) donne le détail.
Voir [`docs/fr/core-spec.md`](./core-spec.md) pour le contrat du Core,
[`docs/fr/production.md`](./production.md) pour l'intégration et les
responsabilités de l'appelant,
[`docs/fr/benchmarks/latest.md`](./benchmarks/latest.md) pour les
performances mesurées, et [`docs/fr/migration-0.2.md`](./migration-0.2.md)
pour passer de la 0.1 à la 0.2.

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
