# Changelog

*[English version](../../CHANGELOG.md)*

Toutes les modifications notables de ce projet sont documentées dans ce fichier.
Le format est basé sur [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/),
et ce projet adhère au [Semantic Versioning](https://semver.org/lang/fr/)
(les versions `0.x.y` sont instables par convention — l'API n'est pas encore figée).

L'historique détaillé — comment chaque bug a été trouvé et corrigé, y compris
les fausses pistes — est conservé dans le journal d'intégration du dépôt interne ;
il n'est pas distribué avec le dépôt public. Ce fichier-ci reste volontairement
lisible en quelques minutes.

## [0.2.0] - 2026-12-11

0.2.0 fait suite à un audit mathématique du Core (2026-12-11). Elle change
le sens des conditions, les valeurs admises, la forme des traces et la façon
dont une cascade est enregistrée : lisez le
[guide de migration](migration-0.2.md) avant de mettre à jour. Toutes les
limites listées pour 0.1.0 sont résolues ; ce qui reste, ce sont des
définitions du contrat, dans la section 9 de
[`docs/fr/core-spec.md`](core-spec.md).

### Ajouté
- Logique à trois valeurs (Kleene forte) : `Truth` (`TRUE`, `FALSE`,
  `UNKNOWN` ; pas un booléen), `Field.exists()`, `ConditionTrace.truth` et
  `detail`, `Decision.has_unknowns` et `unknown_rules`.
- Un univers de valeurs fermé, dates comprises (`datetime.date`,
  `datetime.datetime` avec fuseau), et le module public `sinmonto.codec` :
  encodage texte canonique à aller-retour exact, spécifié avec 68 vecteurs
  de test dans [`docs/fr/codec-format.md`](codec-format.md).
- `EngineConfig`, la configuration publique de `DecisionEngine`.
- Portées des règles : `on=` (types de fait, indexés : une évaluation ne
  regarde que les règles de la portée du fait) et `on_signal=` (types de
  signal).
- Déclarations `emits=`, `writes=` et `derives=`, vérifiées à chaque
  déclenchement.
- `FactSchema` et `FactSchemaError` : un fait racine est vérifié avant toute
  règle, les conditions sont vérifiées à `compile()`, et
  `engine.analysis()` donne les valeurs de vérité que chaque condition peut
  prendre (analyse sûre).
- `HopTrace` et `DecisionTrace.hops` (chaque signal d'une cascade, signaux
  abandonnés compris), `RuleTrace.entity_id` et `error`,
  `Decision.context_versions`.
- `ContextStore.save_all()` : les contextes d'une évaluation sont
  enregistrés de façon atomique.
- `engine.fingerprint` (SHA-256 de la partie déclarative du moteur) et un
  `trace_id` déterministe.
- Tests : tests de propriétés (Hypothesis, `pip install "sinmonto[test]"`)
  des lois de Kleene, du codec et de l'analyse des schémas ; un modèle
  exhaustif des entrelacements du protocole des stores ; un contrôle à
  l'exécution que le Core n'ouvre aucune socket, ne lance aucun processus et
  n'écrit aucun fichier ; les sondes de l'audit ; CI sous Linux, macOS et
  Windows avec CPython 3.11 à 3.14.
- [`docs/fr/migration-0.2.md`](migration-0.2.md) et
  [`docs/fr/codec-format.md`](codec-format.md), en anglais et en français.

### Modifié
- Une condition sur un champ absent vaut `UNKNOWN` (elle valait faux) ;
  `x != r` vaut `NOT (x == r)` ; deux valeurs de sortes différentes ne sont
  pas égales (`True == 1` est faux) et n'ont pas d'ordre entre elles ; un NaN
  rend une comparaison `UNKNOWN` ; les nombres se comparent par valeur
  exacte, quel que soit le contexte décimal du thread.
- `AND` dans `AND` et `OR` dans `OR` sont mis à plat à la construction ; une
  condition a au plus 100 niveaux.
- Une référence est une valeur de l'univers sans NaN ; `in_()` refuse une
  chaîne ; une comparaison d'ordre demande une référence ordonnable.
- Une valeur hors de l'univers lève `TypeError` (elle était copiée sans être
  gelée) ; une datetime avec fuseau est conservée avec un décalage UTC fixe ;
  une datetime sans fuseau lève `ValueError`.
- Une cascade est atomique : une nouvelle version par entité visitée,
  enregistrées en un seul `save_all()` à la fin ; rien n'est enregistré
  quand une exception remonte à l'appelant.
- Un signal dérivé au-delà de `max_derived_depth` figure dans
  `DecisionTrace.hops` avec le statut `"dropped"` (c'était une pseudo-trace
  de règle `__max_derived_depth__`).
- `RuleTrace.matched` et `EvaluationResult.matched` deviennent `outcome` et
  `truth` ; une erreur de règle est tracée avec `error` et sans arbre de
  condition ; `RuleTrace.duration_ms` est retiré.
- Les priorités sont des `int` dans l'intervalle des entiers signés sur
  64 bits.
- `Fact`, `Signal` et `Effect` vérifient leurs champs à la construction ;
  les horodatages sont des `Decimal` finis.
- `sinmonto.__all__` passe de 39 à 45 noms.
- Coûts : [`docs/fr/benchmarks/latest.md`](benchmarks/latest.md) mesure
  0.2.0 face à 0.1.0.

### Corrigé
Constats de l'audit mathématique, chacun avec un test de non-régression
(`tests/test_audit_2026_12_11.py`, `tests/test_p1_logic_properties.py`) :
- Une comparaison indécidable (champ absent, NaN, types sans rapport)
  devenait fausse sans aucun signal, et un `NOT` la rendait vraie :
  `x > 100` et `x <= 100` pouvaient être faux tous les deux, et une règle
  `~(Field("vip") == True)` se déclenchait sur un fait, ou un signal de
  minuterie, sans `vip`.
- Un NaN `Decimal` faisait échouer la règle, alors qu'un NaN `float` donnait
  faux : le résultat dépendait de l'ordre des opérandes de `AND` et `OR`.
- Les priorités n'étaient pas vérifiées : une priorité chaîne faisait lever
  `TypeError` à `evaluate()`, un NaN rendait l'ordre indéfini.
- Une règle dont la condition est vraie sur tout fait (`(a == 1) | AND()`)
  était indexée sur `a` et jamais évaluée sur un fait sans `a`.
- `in_("shell")` testait l'appartenance aux caractères de la chaîne.
- `True == 1` correspondait, et une comparaison entre `Decimal` et `float`
  dépendait du contexte décimal du thread.
- `Fact.timestamp` n'était pas vérifié : un horodatage NaN faisait lever
  `InMemoryFactStore.query()`.
- Des objets au `__eq__` ou au `__bool__` hostiles pouvaient entrer dans les
  payloads et les références.

Trouvés pendant la construction de la 0.2, avec des tests de non-régression
(`tests/test_dsl.py`, `tests/test_engine.py`, `tests/test_c2_freeze.py`) :
- Une condition profonde d'environ 1 000 niveaux faisait lever un
  `RecursionError` brut à l'enregistrement de sa règle. Une condition de plus
  de 100 niveaux est désormais refusée dès sa construction avec
  `InvalidConditionError`.
- Un store de contextes personnalisé dont `get_latest()` renvoyait le
  contexte d'une autre entité était accepté sans rien dire, et tout autre
  objet faisait lever un `AttributeError` brut au moteur.
  `ContextCorruptionError`, déclarée mais jamais levée, l'est désormais dans
  les deux cas, et rien n'est enregistré.
- Un ensemble lu dans un payload ou un contexte est gelé, donc hachable : une
  règle pouvait s'en servir comme clé de mapping ou comme élément d'un
  ensemble, et le moteur l'enregistrait comme un ensemble. À l'évaluation
  suivante de l'entité, le dégel du contexte levait un `TypeError` brut
  (`unhashable type: 'set'`), et `codec.decode()` refusait son encodage :
  l'entité restait bloquée (la 0.1.0 a le même défaut). À ces places, un
  ensemble est désormais gelé en `frozenset`, le seul ensemble hachable,
  comme le format du codec l'exigeait déjà.
- `str(Decimal)` suit le contexte decimal du thread : avec `capitals = 0`, un
  décimal en notation exponentielle s'écrivait `1e+3` au lieu de `1E+3`.
  L'encodage canonique, l'empreinte du moteur, le `trace_id` et les
  descriptions de trace changeaient alors pour des entrées identiques, et
  `codec.decode()` refusait un texte canonique valide. Les décimaux sont
  désormais écrits à travers un contexte fixe
  (`tests/test_a3_determinism.py`).
- La trace d'un `Evaluable` personnalisé (pas une `Rule`) n'était vérifiée
  qu'à sa racine : un nœud en dessous pouvait contenir un objet hors de
  l'univers des valeurs, ce qui faisait échouer tout encodeur de la trace
  (constaté en écrivant la sortie de `sinmonto-cli`). Chaque nœud est
  désormais vérifié et sa valeur gelée.

### Retiré
- `EvaluationContext.commit()`, `RuleTrace.duration_ms` et l'encodeur
  interne `_EngineJSONEncoder` (remplacé par `sinmonto.codec`).

## [0.1.0] - 2026-12-05

**Licence.** 0.1.0 est publiée sous licence Apache 2.0, comme les
pré-versions qui l'ont précédée ; voir `LICENSE`. Le projet n'accepte pas de
contribution de code : les bugs et les questions passent par les issues
([`CONTRIBUTING.md`](CONTRIBUTING.md)), les failles de sécurité par un
signalement privé ([`SECURITY.md`](SECURITY.md)).

Limites connues de cette version, chacune avec le test qui la montre :
section 8 du
[`docs/fr/core-spec.md`](https://github.com/RuleLabs/sinmonto/blob/d31a827/docs/fr/core-spec.md#8-limites-connues)
de 0.1.0 (résolues en 0.2.0).

### Migrer depuis rc6

Une ligne par changement observable : avant, après, ce que fait l'appelant.

- Valeur lue (`FrozenContext.values`, `Fact.payload`, `Effect.payload`,
  `ConditionTrace.actual_value`) : une valeur imbriquée pouvait être mutée,
  y compris l'objet du fait stocké ; toute mutation lève maintenant
  `TypeError`. Copiez d'abord (`dict(...)`, `list(...)`).
- Un `set` lu dans une valeur gelée est un `frozenset` (`isinstance(x, set)`
  devient faux) ; les règles reçoivent toujours un `set` du contexte.
- Une structure qui se contient elle-même était acceptée ; elle lève
  `ValueError` à la construction.
- Un payload ou un contexte de plus de 100 niveaux de conteneurs imbriqués
  levait `RecursionError` à un seuil variable ; il lève `ValueError`. Aplatissez
  les données plus profondes.
- `Fact` et `Effect` acceptaient un payload qui n'est pas un mapping ; ils
  lèvent `TypeError`. Passez un `dict`.
- `ContextStore.save()` lève `StaleContextError` si la version n'est pas
  strictement supérieure à celle enregistrée ; elle remonte de `evaluate()`
  quand deux moteurs partagent un store, quelle que soit la politique
  d'erreur. Relisez le contexte et relancez : un réessai rejoue le hop 0
  (voir [`docs/fr/production.md`](production.md)). Un `ContextStore`
  personnalisé doit faire la comparaison et l'écriture de façon atomique.
  `sinmonto.__all__` passe de 38 à 39 noms (`StaleContextError`).
- `Clock.now()` était recopié tel quel ; `evaluate()` exige un `Decimal` fini
  qui ne recule pas pour l'entité, sinon `ClockError` et rien n'est
  enregistré pour le hop. Renvoyez un `Decimal` ; pour rejouer un historique
  avec une `ManualClock` remise en arrière, utilisez un store neuf.
- Une règle qui place dans le contexte une valeur impossible à geler faisait
  lever une exception brute à `evaluate()`, hors politique d'erreur ; c'est
  une erreur de cette règle, tracée ou levée selon `rule_error_policy`.
- `NOT()` sans enfant ou `NOT(a, b)` étaient acceptés ; ils lèvent
  `InvalidConditionError`. Un `NOT` prend exactement une condition.
- Le `kind` `"NOT"` (majuscules) ne se comportait pas comme `"not"` ; les
  `kind` composites sont normalisés en minuscules.
- Les descriptions de condition qui contiennent un ensemble ou un objet sans
  `__repr__` changent de forme : ensemble trié, objet rendu par son nom de
  classe (`<Obj>`), sans adresse mémoire. Mettez à jour les comparaisons de
  texte de trace.
- `dataclasses.asdict()` et `json.dumps` échouaient sur `Effect`,
  `FrozenContext` et une `Decision` avec effets ; ils fonctionnent. Les
  ensembles restent non sérialisables en JSON.
- Un second `compile()` levait `EngineAlreadyCompiledError` avec le message
  de `add_rule()` ; le message nomme `compile()`.
- Les messages d'exception et les libellés de trace produits par le moteur
  étaient en français ; ils sont en anglais (par exemple
  `(no condition: always true)` au lieu de
  `(pas de condition — toujours vraie)` pour une règle sans condition).
  Mettez à jour les comparaisons de texte de messages ou de trace.
- `RuleTrace.duration_ms` (toujours `Decimal("0")`), les AND/OR chaînés
  imbriqués dans la trace et l'absence de propriété « cascade » sur
  `Decision` sont inchangés : décisions du gate, documentées en section 8 du
  `docs/core-spec.md` de 0.1.0.
- Documentation : `UTILISATION.md` est remplacé par
  [`docs/usage.md`](../usage.md) ; `docs/core-spec.md` et
  `docs/production.md` sont ajoutés ; les documents internes (constitutions,
  journal d'intégration, feuille de route, gabarit) et `CLAUDE.md` ne sont
  plus dans le dépôt public. `CHANGELOG.md` est désormais en anglais ; sa
  version française est ce fichier, `docs/fr/CHANGELOG.md`. Mettez à jour
  vos liens.

### Added
- `StaleContextError` (sous `EngineRuntimeError`) : version de contexte
  périmée à l'enregistrement.
- [`docs/core-spec.md`](../core-spec.md) (contrat du Core),
  [`docs/production.md`](../production.md) (concurrence, rétention,
  réessai), [`docs/usage.md`](../usage.md) et
  [`docs/benchmarks/latest.md`](../benchmarks/latest.md) (chiffres de
  0.1.0, médiane de 15 exécutions, comparés à rc6 avec un contrôle A/A), en
  anglais, avec les versions françaises du contrat, du guide de production
  et du benchmark dans [`docs/fr/`](README.md).
- Tests de contrat : déterminisme entre processus sous plusieurs
  `PYTHONHASHSEED` avec une empreinte de référence, cascades multi-entités
  au-delà d'un hop, imports du Core limités à la stdlib, surface publique,
  limites connues, textes publics et documentation en anglais ; 121 tests au
  total.
- [`SECURITY.md`](SECURITY.md) (versions prises en charge, signalement privé
  des failles) et [`TRADEMARK.md`](TRADEMARK.md) (usage du nom), en anglais et
  en français.

### Changed
- `evaluate()` prend un verrou d'instance réentrant (`RLock`), cascade
  comprise : les évaluations concurrentes d'un même moteur sont sérialisées.
- `FrozenContext.values`, `Fact.payload`, `Effect.payload` et
  `ConditionTrace.actual_value` sont gelés en profondeur (voir « Migrer
  depuis rc6 »).
- Le point de restauration d'une règle est l'état gelé du contexte, pris
  avant la première règle du hop puis après chaque règle ; l'annulation est
  inchangée, l'évaluation plus rapide.
- La description de trace d'une `FieldCondition` à référence immuable est
  mémoïsée à la première évaluation ; le texte des traces est inchangé.
- Contributions : pas de contribution de code ; les bugs et les questions
  passent par les issues ([`CONTRIBUTING.md`](CONTRIBUTING.md)).
- Messages d'exception, libellés de trace et docstrings publiques en
  anglais (voir « Migrer depuis rc6 »).
- `CHANGELOG.md`, le modèle de rapport de bug, les commentaires de
  `pyproject.toml` et du workflow de publication, et la sortie de
  `tests/run_all.py`, `examples/end_to_end.py` et `scripts/test_all.sh` en
  anglais.
- La publication sur PyPI passe par la publication de confiance (trusted
  publishing, OpenID Connect) : le workflow de publication ne lit plus de
  jeton d'API dans les secrets du dépôt.
- Les exemples ne se limitent plus au paiement : l'exemple de démarrage du
  README et `examples/end_to_end.py` appliquent une politique aux appels
  d'outils d'un agent IA, et [`docs/usage.md`](../usage.md) ajoute des règles
  d'exploitation, de sécurité et de paiement.
- Métadonnées du paquet : l'adresse e-mail de l'auteur est retirée ; les
  mots-clés et les classifiers ne désignent plus un seul domaine (retrait
  de `fintech`, `fraud-detection` et de la catégorie Financial ; ajout de
  `policy-engine`, `ai-agents`, `guardrails`, `audit-trail`, etc.).

### Fixed
- Mise à jour perdue : deux évaluations qui partent de la même version de
  contexte ne s'écrasent plus en silence (`StaleContextError`).
- Une mutation d'une valeur lue ne corrompt plus le fait stocké, le contexte
  enregistré ni la trace.
- `asdict()` et la sérialisation JSON promis fonctionnent sur `Effect`,
  `FrozenContext` et `Decision`.
- `NOT` exige exactement un enfant ; la casse du `kind` ne sépare plus
  validation, indexation et évaluation.
- Les descriptions de condition sont déterministes : ni ordre de hash, ni
  adresse mémoire.
- Un contexte impossible à geler est une erreur de la règle qui l'a produit.
- `Fact` et `Effect` refusent un payload qui n'est pas un mapping.
- Un second `compile()` a son propre message.
- Profondeur bornée à 100 niveaux, refus déterministe par `ValueError`.
- L'horloge injectée est validée : `ClockError` est levée, comme son contrat
  l'annonçait.

### Removed
- `docs/benchmark-rc4.md` (chiffres rc4), `UTILISATION.md`, les documents
  internes et `CLAUDE.md` du dépôt public (voir « Migrer depuis rc6 »).

## [0.1.0rc6] - 2026-09-23

### Fixed
- Marqueur `py.typed` (PEP 561) manquant alors que `pyproject.toml`
  déclare déjà le classifier `"Typing :: Typed"` — les outils de typage
  (mypy, pyright) ne faisaient pas confiance aux annotations d'un
  `sinmonto` installé sans ce fichier. Ajouté ; build réel vérifié
  (`python -m build` + `twine check`) sur sdist et wheel.
- Deux notes de doc obsolètes nettoyées (`constitution-noyau.md` §12/§13) :
  le benchmark de charge et le packaging listés comme "pas encore faits"
  l'étaient déjà.

### Note
Rien ne bloque encore un `0.1.0` stable côté code : les points de
`constitution-noyau.md` §12 "reste ouvert" sont explicitement hors
scope pour cette preview, pas des manques. Le vrai jalon restant est
externe : publier sur PyPI (workflow prêt, jamais déclenché) pour
obtenir le premier retour d'usage réel que le README pose comme condition
avant de considérer la 0.x figée.

## [0.1.0rc5] - 2026-09-22

### Fixed
- `AlphaIndex` écartait silencieusement une règle `NOT` (ex. `~(Field("vip") == True)`)
  quand le champ concerné est **absent** du fait — précisément le cas où la
  condition doit matcher. Violait le contrat "un sur-ensemble de candidates,
  jamais un sous-ensemble". Toute règle dont l'arbre de condition contient un
  `NOT` va désormais dans `_unindexed` (toujours candidate).
- `InMemoryFactStore.query()` pouvait lever `KeyError` si un `fact_id` était
  ajouté deux fois (redélivrance amont "at-least-once") et que la première
  occurrence était évincée du ring buffer.
- `_EngineJSONEncoder` plantait (`UnicodeDecodeError`) sur des `bytes` qui ne
  sont pas de l'UTF-8 valide — encode maintenant en base64, sans exception
  possible quelle que soit la séquence d'octets.
- `pyproject.toml` restait à `0.1.0rc3` alors que `sinmonto.__version__` disait
  déjà `0.1.0rc4` — deux sources de vérité contradictoires (`pip show sinmonto`
  mentait). Passé en versioning dynamique (`[tool.hatch.version]` lit
  `sinmonto/_version.py`) : une seule source de vérité désormais, structurellement.
- File FIFO de la cascade de signaux dérivés : `list.pop(0)` (O(n), donc O(n²)
  cumulé) remplacé par `collections.deque.popleft()` (O(1)).

Les 4 bugs et le point de performance ont été trouvés par un audit adversarial
(Grok, campagne de benchmark rc4). Les détails de reproduction et de correction
sont conservés dans le journal d'intégration interne ; ce changelog en garde le
résumé public (entrée du 22 septembre 2026).

### Added
- `docs/benchmark-rc4.md` et `scripts/benchmark.py` — chiffres mesurés
  (pas estimés) et harness reproductible pour l'évaluation, la cascade, le
  `FactStore`, la comparaison avec une boucle Python nue et la mémoire.

## [0.1.0rc4] - 2026-09-22

### Added
- Cascade de signaux dérivés : `EvaluationResult.derived_signals` est
  désormais traité par une file FIFO interne à `evaluate()` (jamais
  réinjecté dans le même cycle), avec `max_derived_depth` réellement
  appliqué (défaut : 3). Une seule `Decision` agrège les effets et la
  trace de toute la cascade.
- `MaxDerivedDepthExceededError` (`EngineRuntimeError`) : levée quand
  `rule_error_policy="fail_loud"` et qu'un signal dérivé dépasserait
  `max_derived_depth` ; sous `continue`/`fail_fast`, le signal est
  abandonné mais tracé explicitement (`rule_id="__max_derived_depth__"`)
  et `Decision.has_errors` passe à `True` — jamais de troncature
  silencieuse.
- `RuleTrace.hop` et `RuleTrace.trigger_signal_id` (défauts
  rétrocompatibles) pour distinguer deux évaluations du même `rule_id` à
  des hops différents de la cascade.
- 8 nouveaux tests couvrant la cascade (agrégation en une Decision,
  visibilité du contexte entre hops, chaînage de la causality — y compris
  à travers deux `entity_id` différents —, comportement aux deux bornes
  de `max_derived_depth`).

### Changed
- Racine du dépôt allégée : les documents de gouvernance (constitutions, journal
  d'intégration, roadmap, contrat vivant) déplacés vers `docs/`. Aucun changement
  fonctionnel du noyau.
- Surface publique : 38 noms dans `sinmonto.__all__` (37 + `MaxDerivedDepthExceededError`).

## [0.1.0rc3] - 2026-08-07

### Fixed
- `Fact.payload` / `Effect.payload` : copie **profonde** (`copy.deepcopy`) au lieu
  d'une copie superficielle — une valeur imbriquée (liste, dict) mutée après
  construction ne pouvait plus corrompre l'objet, mais restait encore accessible
  en mutation directe à travers le proxy. `Effect.payload` n'avait auparavant
  aucune protection du tout.
- Packaging : `CLAUDE.md` (symlink vers `AGENTS.md`) correctement préservé lors
  de la création d'archives (`zip -y`).

### Changed
- La garantie de déterminisme bit-à-bit (mêmes entrées ⇒ même sortie) exclut
  désormais explicitement `DecisionTrace.trace_id` (UUID généré à chaque
  évaluation, non reproductible par construction).

## [0.1.0rc2] - 2026-08-07

### Added
- Atomicité réelle des règles : snapshot de `ctx._values` avant chaque
  `rule.evaluate()`, restauré si la règle lève une exception — une mutation
  directe via `ctx.set()` ne survit plus à un crash.
- Validation `Signal.entity_id` contre `fact.entity_id` (`ValueError` explicite
  si les deux sont fournis et diffèrent).
- Validation à la construction des opérateurs `FieldCondition` et des `kind`
  de `CompositeCondition` (`InvalidConditionError` immédiate).
- `InvalidEffectError` sur un retour d'action non reconnu, ou un retour direct
  d'`EvaluationResult` (désormais interdit — pouvait écraser la trace déjà
  calculée par la règle).
- Copie défensive de `Fact._payload` à la construction.
- `causality` chaînée : `(fact.fact_id, *fact.causality)` pour un fait,
  `(signal.signal_id,)` pour un timer (au lieu de vide).
- Code de sortie non nul du mini-runner de tests (`_testing.py`) en cas
  d'échec — exploitable en CI.

### Fixed
- Copie profonde du contexte à `commit()` et au rechargement d'un
  `FrozenContext` existant — un objet imbriqué muté après coup ne corrompt
  plus rétroactivement un état déjà figé.
- `InMemoryFactStore(max_facts=0)` lève un `ValueError` clair au lieu d'un
  `IndexError` obscur.

### Changed
- Contrat public clarifié : les 37 noms de `sinmonto.__all__` sont la
  surface stable, remplaçant un placeholder de documentation ("Symbole")
  jamais réellement implémenté.
- Version, licence (Apache-2.0) et nom du package verrouillés de façon
  cohérente dans tous les fichiers de gouvernance.

## [0.1.0-rc1] - 2026-08-04

### Added
- Première version assemblée et testée de bout en bout du noyau `sinmonto`.
- Objets fondamentaux : `Fact`, `Signal`, `Effect`, `Decision`, `EvaluationResult`,
  horloge injectée (`Clock` / `ManualClock`).
- Contexte à deux phases (`EvaluationContext` mutable → `FrozenContext` immuable
  via `commit()`), avec persistance par entité (`ContextStore` /
  `InMemoryContextStore`).
- DSL de conditions (`Field`, opérateurs, compositions AND/OR/NOT) et
  décorateur `@rule`.
- Moteur (`DecisionEngine`) : indexation alpha légère, `compile()` /
  `evaluate()`, politiques d'erreur `continue` / `fail_fast` / `fail_loud`.
- Traces d'explication en arbre (`ConditionTrace`, `RuleTrace`, `DecisionTrace`).
- Tie-breaking déterministe à priorité égale (ordre d'insertion stable).
- Suite de tests interne sans dépendance externe (mini-runner par module +
  `examples/end_to_end.py`).

### Known limitations (assumées, documentées dès le départ)
- Signaux dérivés acceptés par l'API mais non traités (pas de cascade de règles).
- `RuleTrace.duration_ms` toujours à zéro (non mesuré).
- Pas de fenêtres temporelles, de FSM, ni de `engine.replay()`.
