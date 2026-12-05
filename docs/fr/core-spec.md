# Contrat public du Core Sinmonto

*[English version](../core-spec.md)*

Ce document décrit le comportement observable du package Python `sinmonto`.
Il remplace les suppositions tirées de commentaires internes ou de prototypes.
Il décrit le Core livré par le dépôt ; il ne spécifie pas une plateforme,
un exécuteur d'effets ou un adaptateur de stockage particulier.

## 1. Portée et surface publique

Le Core évalue des règles sur des signaux et des faits, conserve un contexte
par entité et renvoie une décision accompagnée d'une trace. Il n'exécute pas
les objets `Effect` qu'il produit. Le traitement externe de ces effets relève
de l'application appelante.

Le contrat Python public est la liste `sinmonto.__all__`. Les 39 noms actuels
sont les suivants :

```python
__version__
EngineError
EngineConfigurationError
EngineNotCompiledError
EngineAlreadyCompiledError
DuplicateRuleError
InvalidConditionError
InvalidEffectError
EngineRuntimeError
RuleEvaluationError
ContextCorruptionError
ClockError
MaxDerivedDepthExceededError
StaleContextError
BackendError
Clock
ManualClock
Fact
Signal
Effect
Evaluable
EvaluationResult
Decision
EvaluationContext
FrozenContext
FactStore
InMemoryFactStore
ContextStore
InMemoryContextStore
ConditionTrace
RuleTrace
DecisionTrace
Field
FieldCondition
CompositeCondition
Rule
rule
AlphaIndex
DecisionEngine
```

Chaque nom de cette liste s'importe depuis `sinmonto`. Les modules et objets
non exposés par `__all__`, notamment ceux dont le nom commence par `_`, sont
internes et ne constituent pas une API stable. Le code ne fournit pas de
classe publique `EngineConfig`.

Le constructeur courant de `DecisionEngine` accepte un `clock`, un
`fact_store` et un `context_store` facultatifs. En l'absence de stores fournis,
il crée `InMemoryFactStore` et `InMemoryContextStore`. L'horloge par défaut est
`ManualClock`, pas l'horloge murale du système.

L'horloge injectée est validée avant l'enregistrement de chaque contexte :
`now()` doit renvoyer un `Decimal` fini, qui ne recule pas par rapport au
dernier contexte enregistré pour la même entité. L'égalité est permise : les
hops d'une même cascade partagent souvent le même instant. Sinon,
`evaluate()` lève `ClockError` (sous-classe de `EngineRuntimeError`) et
n'enregistre rien pour ce hop ; l'erreur remonte à l'appelant quelle que soit
la politique d'erreur des règles. Pour rejouer un historique avec une
`ManualClock` remise en arrière, utilisez un store neuf.

## 2. Modèle de données et règles

- `Fact` représente les données d'une entité à un instant donné. Son payload,
comme celui d'un `Effect`, est un mapping (en pratique un `dict`) ; tout autre
type est refusé à la construction avec `TypeError`. Un payload compte au plus
100 niveaux de conteneurs imbriqués, le mapping du haut compris (voir
section 6).
- `Signal` déclenche une évaluation. Avec un `Fact`, son `entity_id` est
automatiquement repris du fait si non fourni. S'il est fourni, il doit être
identique à celui du fait. Sans fait, `entity_id` est obligatoire.
- `Effect` décrit un résultat à exécuter en dehors du moteur ; il n'appelle
pas lui-même une base de données, un service ou un réseau.
- Une action de règle peut retourner `None`, un `Effect`, un `Signal`, un
dictionnaire de deltas de contexte, ou une liste/tuple de ces valeurs.
Un retour d'un autre type fait lever `InvalidEffectError` par
`Rule.evaluate` ; dans le moteur, c'est une erreur de règle ordinaire,
traitée selon la politique décrite en section 4 (tracée, ou
`RuleEvaluationError` causée par `InvalidEffectError`).
- Une règle sans condition correspond à chaque fait candidat. Une règle avec
condition ne correspond que si l'arbre de condition renvoie `True`.

L'application doit maintenir les actions de règle déterministes et, dans la
mesure du possible, sans effet externe. En particulier, ne faites pas d'appel
réseau ou d'écriture externe dans une action : retournez un `Effect` et faites
son exécution dans un composant distinct.

## 3. Contrat des conditions

`Field` construit des conditions élémentaires par surcharge des opérateurs :
`==`, `!=`, `>`, `>=`, `<`, `<=`, et `in_`. Les opérateurs internes acceptent
les alias `eq`, `ne`/`neq`, `gt`, `ge`/`gte`, `lt`, `le`/`lte` et `in`.

Si le fait est absent ou si le champ demandé n'existe pas, une condition de
champ renvoie `False` avec `actual_value=None`. Si une comparaison lève
`TypeError` ou `ValueError`, la condition renvoie `False` plutôt que de
laisser cette erreur de comparaison sortir de l'évaluation.

`CompositeCondition.kind` est normalisé en minuscules lors de la construction.
Les seules valeurs admises sont `and`, `or` et `not`. `NOT` exige exactement
un enfant ; une construction avec zéro ou plusieurs enfants lève
`InvalidConditionError`.

Les identités et l'évaluation des composites sont les suivantes :

- `AND()` sans enfant vaut `True`.
- `OR()` sans enfant vaut `False`.
- `AND` s'arrête au premier enfant faux ; les suivants ne sont pas évalués.
- `OR` s'arrête au premier enfant vrai ; les suivants ne sont pas évalués.
- `NOT` inverse le résultat de son unique enfant.
- Les chaînages `&` et `|` restent imbriqués. Ils ne sont pas aplatis dans
l'arbre de trace ; cette forme est observable et volontaire pour cette version.

La trace d'une condition composite contient uniquement les enfants réellement
évalués. Un enfant ignoré par court-circuit n'apparait pas dans `children`.
Les listes et tuples fournis à une condition conservent leur ordre. Les
ensembles et mappings intégrés dans une description sont rendus dans un ordre
canonique. Une feuille opaque sans `__repr__` personnalisé est décrite par
son nom de classe plutôt que par son adresse mémoire.

Pour une classe utilisateur qui définit son propre `__repr__`, cette méthode
reste du code utilisateur : sa représentation doit être déterministe pour
participer à une description déterministe. Le Core normalise le motif courant
d'adresse ` at 0x...`, mais ne peut pas corriger une représentation qui
introduit une autre source de variabilité.

La description d'une `FieldCondition` est calculée une seule fois, à sa
première évaluation, puis réutilisée, lorsque sa référence est d'un type exact
immuable (`None`,
`bool`, `int`, `float`, `complex`, `str`, `bytes`, `Decimal`, ou un `tuple` ou
`frozenset` composé uniquement de ces types). Pour toute autre référence
(liste, dict, set, sous-classe, objet utilisateur), elle reste calculée à
chaque évaluation : une mutation de la référence après construction est donc
visible dans la trace suivante. Le texte produit est le même dans les deux cas,
et rien n'est calculé à la construction de la condition. Ce cache n'est pas
un champ dataclass : `dataclasses.fields()`, `asdict()`, `repr`, l'égalité et
le hash de `FieldCondition` sont inchangés, et une copie ou un pickle repart
sans cache.

## 4. Ordre d'évaluation et décision

Il faut enregistrer les règles, puis appeler `compile()`, avant `evaluate()`.
L'ajout d'une règle après compilation, comme un second appel à `compile()`,
lève `EngineAlreadyCompiledError` ; évaluer avant compilation lève
`EngineNotCompiledError`.

Le moteur utilise un index pour sélectionner les règles candidates. Il les
réordonne ensuite par priorité décroissante. À priorité égale, l'ordre
d'enregistrement est conservé. Cet ordre fait partie de la sortie déterministe.

Les règles qui correspondent peuvent produire des effets, des signaux dérivés
et des deltas du contexte. Le moteur traite les signaux dérivés dans une file
FIFO : le signal racine est au hop `0`, puis les signaux dérivés au hop `1`,
et ainsi de suite. Le contexte est séparé par `entity_id` et rechargé au début
de chaque hop. Les deltas ne deviennent visibles qu'au contexte de l'entité
de ce hop ; ils ne sont pas fusionnés entre entités.

La configuration interne actuelle fixe `max_derived_depth` à `3` et
`rule_error_policy` à `continue`. Ces clés sont privées : le dictionnaire
`_config` n'est pas une interface de configuration publique et sa mutation
n'est pas couverte par le contrat.

Avec cette politique par défaut, un signal qui dépasserait la profondeur est
abandonné, une entrée d'erreur spéciale est ajoutée à la trace et
`Decision.has_errors` devient `True`. Avec la politique interne `fail_loud`,
le dépassement lève `MaxDerivedDepthExceededError`. Les règles qui plantent
sont tracées ; selon la politique interne, le moteur continue, arrête les
règles restantes du hop courant ou lève `RuleEvaluationError`.

Une règle qui plante n'applique jamais partiellement ses changements de
contexte : le contexte du hop est restauré tel qu'il était avant cette règle,
y compris si l'action l'a modifié directement avant de lever une exception.
Le contexte produit par chaque règle est gelé avant de passer à la suivante :
une règle qui y place une valeur que le Core ne sait pas geler (structure
cyclique, objet que `copy.deepcopy` refuse, imbrication trop profonde), par
son delta ou par `ctx.set()`, est une règle qui plante, traitée selon la même
politique.

`Decision` renvoie les `effects` de toute la cascade, ainsi qu'une trace
agrégée. `Decision.signal_id` et `Decision.entity_id` restent ceux du signal
racine, même si la cascade touche d'autres entités. Les contextes des entités
visitées sont enregistrés dans le store, mais cette `Decision` ne fournit pas
un objet décision distinct par entité.

`Decision.context_version` et `Decision.trace.context_version` sont la version
finale enregistrée pour l'entité racine une fois la file de cascade épuisée.
Ce n'est pas la version lue au début du hop racine. Si une cascade revient
sur l'entité racine, cette valeur reflète aussi son dernier commit.

### Sauvegarde concurrente et versionnement du contexte

`ContextStore.save(frozen)` refuse un contexte dont `version` n'est pas
strictement supérieure à celle du contexte déjà enregistré pour la même entité.
Le store lève alors `StaleContextError`, une sous-classe publique de
`EngineRuntimeError`. La règle porte sur une version strictement croissante ;
elle n'impose pas un incrément exact de `+1` pour chaque sauvegarde.

La comparaison de version et l'écriture doivent être atomiques.
`InMemoryContextStore` réalise ces deux opérations sous un verrou. Si deux
moteurs partagent un store, lisent la même version puis tentent d'enregistrer
la même version suivante, un seul enregistrement réussit ; l'autre reçoit
`StaleContextError`. Le verrou
interne de `DecisionEngine` sérialise les évaluations de cette même instance,
mais ne coordonne pas plusieurs instances de moteur ou plusieurs processus.
Tout `ContextStore` personnalisé doit fournir son propre contrôle atomique ;
une lecture suivie d'une écriture inconditionnelle ne protège pas des mises à
jour perdues.

`StaleContextError` remonte à l'appelant de `evaluate()`, indépendamment de la
politique interne de gestion des erreurs de règle. Le moteur ne l'enregistre
pas comme une erreur de règle ordinaire et ne lance aucun réessai automatique.
L'appelant peut relire le contexte courant puis décider de relancer l'évaluation.
Un tel réessai réexécute les règles : leurs actions doivent donc être idempotentes
et ne pas effectuer elles-mêmes d'effets externes. Le commit se fait par hop ;
une cascade entière n'est pas une transaction globale et un contexte déjà
committé à un hop antérieur peut rester enregistré si un hop ultérieur échoue.
Voir aussi le [guide de production](./production.md) pour les stratégies de
réessai, d'idempotence et de stockage.

La recette suivante indique si la trace contient une évaluation de règle à un
hop dérivé :

```python
any(t.hop > 0 for t in decision.trace.rule_traces)
```

Cette recette ne prouve pas qu'un signal dérivé a été produit ou traité si ce
signal ne déclenche aucune règle candidate : dans ce cas, aucun `RuleTrace`
à ce hop ne permet de le détecter. `RuleTrace` ne comporte pas de champ
`entity_id` ; la trace seule ne relie donc pas explicitement chaque hop à une
entité lors d'une cascade multi-entité.

## 5. Trace et déterminisme

`DecisionTrace` contient notamment le `signal_id`, l'`entity_id` racine, les
traces des règles, `context_version` et `evaluation_order`. Chaque `RuleTrace`
porte le nom de la règle, le résultat, l'arbre de condition, le hop et le
signal qui a déclenché cette évaluation.

`RuleTrace.duration_ms` vaut toujours `Decimal("0")` dans cette version ;
ce champ ne mesure pas le temps d'exécution.

À entrées identiques, avec le même ordre d'enregistrement et une horloge
contrôlée, le moteur vise des décisions, effets, ordres, contextes et
descriptions de conditions déterministes. `DecisionTrace.trace_id` est une
exception explicite : c'est un UUID aléatoire nouveau pour chaque évaluation.
La sonde de référence est rejouée dans des processus distincts avec plusieurs
valeurs de `PYTHONHASHSEED`, et sa sortie est comparée à une empreinte fixée
dans le test : la CI la retrouve identique sur CPython 3.11, 3.12 et 3.13
(Linux). Cette vérification ne constitue pas une preuve bit-à-bit sur
d'autres systèmes ou pour tous les `__repr__` définis par les applications.

## 6. Immuabilité et valeurs opaques

Les dictionnaires passés en entrée restent librement modifiables par
l'appelant. Lorsqu'un `Fact`, un `Effect` ou un `FrozenContext` les expose,
le Core en fait une copie puis gèle récursivement les conteneurs pris en
charge. Une mutation d'un mapping, d'une liste ou d'une autre valeur gelée
lève `TypeError`. Une structure conteneur qui se contient elle-même est
refusée à la construction avec `ValueError`, de même qu'une structure de plus
de 100 niveaux de conteneurs imbriqués (`dict`, `list`, `tuple`, `set`,
`frozenset`), le mapping du haut compris : le payload d'un `Fact` ou d'un
`Effect`, ou le dictionnaire des valeurs d'un contexte, qui laisse donc
99 niveaux à une valeur du contexte. Une valeur déjà gelée placée dans un
nouveau conteneur compte avec sa propre profondeur. La borne est fixe : elle
ne dépend ni de la pile de l'appelant ni de la limite de récursion de Python.
Une feuille opaque trop profonde pour que `copy.deepcopy` la copie est
refusée avec `ValueError`.

Les types observables sont à noter : un `set` gelé est exposé comme un
`frozenset`, puis redevient un `set` lorsque le contexte est dégelé pour une
évaluation ultérieure. Les listes, tuples et mappings conservent l'égalité
avec les types d'origine, mais leurs conteneurs gelés ne doivent pas être
mutés.

Une feuille opaque qui n'est pas l'un des conteneurs pris en charge est
copiée par `deepcopy`, mais son objet n'est pas rendu immuable. Une méthode
mutante de cet objet reste donc appelable sur la copie contenue dans la
structure gelée ; elle ne doit toutefois pas muter l'objet initial conservé
par l'appelant. Cette limite s'applique aussi à une telle valeur exposée via
`ConditionTrace.actual_value`.

`ConditionTrace.actual_value` est la valeur gelée lue dans le fait, pas
l'objet d'origine : une mutation à travers elle lève `TypeError` et ne peut
pas modifier le fait stocké.

## 7. Sérialisation

`dataclasses.asdict()` peut convertir les structures de données prises en
charge (`Effect`, `FrozenContext`, `Decision`, y compris les effets d'une
décision) en structures de dictionnaires. L'encodeur interne
`_EngineJSONEncoder` encode `Decimal` sous la forme
`{"__type": "Decimal", "value": "..."}`, les UUID sous la forme
`{"__type": "UUID", "value": "..."}` et les `bytes` en Base64 sous la
forme `{"__type": "bytes", "value": "..."}`.

Cet encodeur interne est privé et n'est pas dans `__all__`. Son comportement
n'est pas un point d'extension public garanti. Les ensembles (`set`,
`frozenset`) ne sont pas sérialisables par cet encodeur : `json.dumps` lève
`TypeError`. Un tuple devient une liste JSON. Les types personnalisés ou les
valeurs opaques peuvent demander un encodeur propre à l'application. Aucun
décodeur complet de ces marqueurs JSON n'est fourni par le Core.

`copy.deepcopy` et `pickle` fonctionnent sur `Fact`, `Effect`,
`FrozenContext` et `Decision` ; les conteneurs gelés restent gelés après
l'aller-retour.

## 8. Limites connues

Ces limites font partie du contrat de cette version : le comportement décrit
est celui du Core livré, et le test cité le montre. Ce ne sont pas des
promesses de fonctions à venir.

| Limite | Test qui montre le comportement |
|---|---|
| `RuleTrace.duration_ms` vaut toujours `Decimal("0")` ; le temps d'exécution n'est pas mesuré. | `test_b1_engine_duration_ms_is_always_zero` |
| Les AND/OR chaînés restent imbriqués dans la trace (`(A & B) & C` a deux enfants au sommet) ; évaluation et court-circuit sont corrects. | `test_composite_and_short_circuit` |
| La recette `any(t.hop > 0 ...)` ne voit pas un signal dérivé qui ne déclenche aucune règle, alors que son contexte est bien committé ; `RuleTrace` ne porte pas d'`entity_id`. | `test_b3_cascade_recipe_with_and_without_cascade` |
| `Decision.context_version` est la version finale de l'entité racine après la cascade, pas celle du hop racine. | `test_b3_context_version_is_final_root_version_after_cascade` |
| Une feuille opaque (objet utilisateur) est copiée mais pas gelée : ses méthodes mutantes restent utilisables sur la copie. | `test_c2_opaque_leaf_is_copied` |
| Un `set` lu dans une valeur gelée est un `frozenset` ; les règles reçoivent de nouveau un `set`. | `test_c2_types_and_equality_preserved`, `test_c2_thaw_restores_types_across_hops` |
| Une structure qui se contient elle-même est refusée par `ValueError`. | `test_c2_cyclic_structure_error` |
| L'encodeur JSON n'écrit ni `set` ni `frozenset` (`TypeError`) ; un tuple devient une liste. | `test_c5_sets_are_not_json_serializable_and_tuples_become_lists` |
| Une cascade n'est pas transactionnelle : chaque hop committe, et un réessai rejoue le hop 0 par-dessus le contexte déjà enregistré. | `test_c1_retry_after_hop_error_replays_hop_zero` |
| Le verrou de `DecisionEngine` ne couvre que son instance ; deux moteurs qui partagent un store se départagent par `StaleContextError`. | `test_c1_two_engines_shared_store_stale_error` |
| `InMemoryFactStore` est hors de la garantie de concurrence : `query()` n'est pas isolé d'un `append()` concurrent. | `test_c1_fact_store_query_is_not_isolated_from_append` |
| Les stores mémoire ne sont pas persistants ; `InMemoryContextStore` n'a ni plafond ni éviction ; `InMemoryFactStore` est borné à `max_facts` (100 000 par défaut). Voir [`production.md`](./production.md). | `test_e1_context_store_keeps_every_entity_without_eviction`, `test_e1_fact_store_evicts_oldest_at_max_facts` |
| Le déterminisme est vérifié par une empreinte de référence, identique sous plusieurs `PYTHONHASHSEED` et sur CPython 3.11, 3.12 et 3.13 (CI Linux) ; il n'est pas vérifié sur d'autres systèmes. Un `__repr__` utilisateur doit être déterministe : seul le motif ` at 0x...` est normalisé. | `test_a3_fingerprint_is_identical_for_versioned_hash_seeds`, `test_a6_custom_repr_address_pattern_is_normalized` |
| La vérification « hors-ligne » est une analyse statique des imports (AST) : elle ne détecte pas un import dynamique et ne prouve pas seule l'absence de connexion réseau. | `test_e2_core_has_only_stdlib_or_internal_static_imports` |
| Aucune interface de configuration publique : `rule_error_policy` et `max_derived_depth` sont des clés privées de `_config`. | `test_a4_all_matches_the_versioned_39_name_reference` |

Hors contrat : les actions utilisateur exécutent du code arbitraire, que le
Core ne sandboxe pas ; les fenêtres temporelles, les machines à états et
`engine.replay()` ne font pas partie de cette version.

Un audit produit par le projet est un contrôle interne, pas une
certification externe.

## 9. Tests de contrat associés

Les noms de tests stables qui exercent des parties de ce contrat sont
notamment :

- `test_a1_not_requires_exactly_one_child`
- `test_a3_fingerprint_is_identical_for_versioned_hash_seeds`
- `test_a4_all_matches_the_versioned_39_name_reference`
- `test_a4_every_export_can_be_imported_from_the_package_root`
- `test_a5_kind_is_normalized_and_indexed_consistently`
- `test_a6_opaque_reference_has_no_memory_address`
- `test_c2_values_nested_mutation_raises`
- `test_c2_opaque_leaf_is_copied`
- `test_c2_cyclic_structure_error`
- `test_c5_asdict_json_roundtrip`
- `test_d1_chain_crosses_three_entities_in_three_hops`
- `test_d1_cross_entity_cycle_stops_at_max_depth_with_trace`
- `test_e2_core_has_only_stdlib_or_internal_static_imports`
- `test_a7_unfreezable_delta_is_a_traced_rule_error_and_other_rules_survive`
- `test_a8_fact_and_effect_payload_must_be_a_mapping`
- `test_a9_second_compile_message_names_compile`
- `test_c6_payload_deeper_than_100_levels_raises_value_error`
- `test_c6_depth_counts_already_frozen_values`
- `test_e3_clock_must_return_a_finite_decimal`
- `test_e3_clock_going_backwards_raises_clock_error_and_saves_nothing`
- `test_e3_clock_error_ignores_rule_error_policy`
