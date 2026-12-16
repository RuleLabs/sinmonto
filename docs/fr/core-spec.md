# Contrat public du cœur de Sinmonto

*[English version](../core-spec.md)*

Ce document décrit le comportement observable du paquet Python `sinmonto`,
version 0.2. Il décrit le cœur livré par le dépôt ; il ne spécifie ni une
plateforme, ni un exécuteur d'effets, ni un adaptateur de stockage
particulier. Les changements depuis la 0.1 sont listés dans le
[guide de migration](./migration-0.2.md).

## 1. Périmètre et surface publique

Le cœur évalue des règles sur des signaux et des faits, tient un contexte par
entité et renvoie une décision accompagnée d'une trace. Il n'exécute pas les
objets `Effect` qu'il produit : leur traitement revient à l'application
appelante.

Le contrat Python public est la liste `sinmonto.__all__`, 45 noms :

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
FactSchemaError
BackendError
Truth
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
HopTrace
DecisionTrace
Field
FieldCondition
CompositeCondition
Rule
rule
FactSchema
AlphaIndex
EngineConfig
DecisionEngine
codec
```

Chaque nom s'importe depuis `sinmonto` ; `codec` est un module public
(`from sinmonto import codec`, ou `import sinmonto.codec`). Les modules et
objets absents de `__all__`, en particulier ceux dont le nom commence par
`_`, sont internes et ne forment pas une API stable.

`DecisionEngine(clock=None, fact_store=None, context_store=None, *,
config=None, schemas=None)` : l'horloge par défaut est `ManualClock()` (pas
l'horloge du système), les stores par défaut sont `InMemoryFactStore` et
`InMemoryContextStore`, la configuration par défaut est `EngineConfig()`.
`EngineConfig(rule_error_policy="continue", max_derived_depth=3)` est une
dataclass figée : `rule_error_policy` vaut `"continue"`, `"fail_fast"` ou
`"fail_loud"`, `max_derived_depth` est un `int` >= 0 ; toute autre valeur
lève `EngineConfigurationError`. `schemas` est une liste de `FactSchema`, au
plus un par type de fait (section 5).

## 2. Modèle de données et règles

- `Fact(fact_id, entity_id, fact_type, _payload, timestamp, causality=())` :
  `fact_id` est un `uuid.UUID`, `entity_id` et `fact_type` des chaînes non
  vides, `timestamp` un `Decimal` fini, `causality` une suite d'UUID
  (stockée en tuple). Le payload est un mapping de valeurs de l'univers
  (section 3), copié et gelé en profondeur, exposé par `payload`.
- `Signal(signal_id, fact, signal_type, timestamp, entity_id=None)` : avec un
  fait, `entity_id` en est tiré s'il est omis et doit lui être égal s'il est
  donné ; sans fait (signal de minuterie), `entity_id` est obligatoire.
- `Effect(effect_type, payload, rule_id)` décrit une action à exécuter hors du
  moteur ; son payload est gelé comme celui d'un fait.
- Chaque champ est validé à la construction : un mauvais type lève
  `TypeError`, une mauvaise valeur (nom vide, horodatage NaN ou infini,
  entité discordante) lève `ValueError`.
- `Rule(rule_id, priority=0, condition=None, action=None, *, on=None,
  on_signal=None, emits=None, writes=None, derives=None)`. `priority` est un
  `int` (pas un `bool`) dans l'intervalle des entiers signés sur 64 bits.
  `action(ctx, fact)` ne s'exécute que si la condition vaut `TRUE` et renvoie
  `None`, un `Effect`, un `Signal`, un `dict` de deltas de contexte, ou une
  liste ou un tuple de ceux-ci ; tout autre retour lève
  `InvalidEffectError`, erreur de cette règle.
- Portée : `on` (types de fait) et `on_signal` (types de signal) sont une
  chaîne ou une collection de chaînes. Une règle n'est candidate que pour un
  fait dont le `fact_type` est dans `on`, et que pour un signal dont le
  `signal_type` est dans `on_signal` ; `None` signifie tous les types. Une
  règle avec `on` n'est jamais candidate pour un signal sans fait. Hors de sa
  portée, une règle n'est pas évaluée et ne compte pas.
- Déclaration : `emits` (types d'effet), `writes` (clés de contexte) et
  `derives` (signaux dérivés permis ou non). `None` signifie non déclaré. Une
  règle dont l'action produit un type d'effet hors de `emits`, change une clé
  de contexte hors de `writes` (clé ajoutée, retirée, ou dont l'encodage
  canonique change), ou dérive un signal alors que `derives=False`, échoue
  avec `InvalidEffectError` : le moteur la traite comme toute erreur de
  règle, et rien de ce qu'elle a produit n'est gardé.
- `@rule(name=..., priority=..., condition=..., engine=..., on=..., ...)`
  construit une `Rule` à partir d'une fonction et l'enregistre quand
  `engine` est donné.
- `Evaluable` est le protocole de tout objet règle : `rule_id`, `priority`,
  `condition`, les attributs facultatifs `on`, `on_signal`, `emits`,
  `writes`, `derives`, et `evaluate(ctx, fact) -> EvaluationResult(truth,
  effects, derived_signals, context_delta, condition_trace)`. Le moteur
  vérifie le résultat : `truth` est un `Truth`, un résultat qui n'est pas
  `TRUE` ne porte ni effet, ni signal dérivé, ni delta, et la trace
  (éventuelle) s'accorde avec `truth` et est vérifiée nœud par nœud : des
  nœuds `ConditionTrace` (100 niveaux au plus) d'un genre documenté, des
  textes `str`, des valeurs `Truth`, et des valeurs lues de l'univers, gelées
  comme pour une `Rule` intégrée. Une violation est une erreur de la règle
  (`InvalidEffectError`), traitée selon `rule_error_policy`.

Les actions doivent être déterministes et sans effet externe : renvoyer un
`Effect` et l'exécuter dans un composant séparé. Les actions sont du code de
confiance (section 9).

## 3. Univers des valeurs

Les valeurs admises dans un payload, un contexte et une référence de
condition forment un univers fermé.

- Feuilles (types exacts ; les sous-classes sont refusées) : `None`, `bool`,
  `int` (au plus 2000 bits), `float`, `Decimal`, `str`, `bytes`,
  `uuid.UUID`, `datetime.date`, `datetime.datetime` avec fuseau.
- Conteneurs : tout `Mapping`, `list`, `tuple`, `set`, `frozenset` (et leurs
  sous-classes), gelés sous une forme canonique en lecture seule ; au plus
  100 niveaux de conteneurs imbriqués, mapping de premier niveau d'un payload
  compris.
- Une clé de mapping et un élément d'ensemble sont des valeurs hachables. Un
  ensemble gelé (lu dans un payload ou un contexte) est hachable, donc une
  règle peut l'y placer : à ces places, y compris dans un tuple, il est gelé
  en `frozenset`, le seul ensemble hachable, et redevient un `frozenset` au
  dégel. Un mapping ou une liste y sont refusés avec `TypeError`.
- Toute autre valeur lève `TypeError`, avec le chemin de la valeur fautive ;
  une valeur invalide d'un type admis lève `ValueError` (structure
  cyclique, trop profonde, entier trop grand, `datetime` sans fuseau, NaN
  comme élément d'ensemble ou clé de mapping).
- Une `datetime` avec fuseau est gelée avec un décalage UTC fixe
  (`datetime.timezone`) valable à cet instant : le nom du fuseau n'est pas
  conservé, le décalage l'est.

Sortes : nul, booléen, nombre (`int`, `float`, `Decimal`), texte, octets,
uuid, jour (`date`), instant (`datetime`), séquence (`list`, `tuple`),
ensemble (`set`, `frozenset`), mapping.

Égalité (`==`, `!=`, `in_`), définie par le moteur :

- deux valeurs de sortes différentes sont différentes : `True == 1` vaut
  `FALSE`, un jour n'est jamais égal à un instant ;
- les nombres se comparent par leur valeur réelle exacte :
  `1 == 1.0 == Decimal("1.00")`, `Decimal("0.1") != 0.1` (le flottant est une
  fraction binaire), `-0.0 == 0` ;
- NaN (flottant ou `Decimal`, silencieux ou signalant) rend `UNKNOWN` toute
  comparaison qui l'implique, y compris à l'intérieur d'une séquence ou d'un
  mapping ;
- une liste est égale à un tuple élément par élément ; ensembles et mappings
  se comparent comme ensembles et clé par clé ;
- deux instants sont égaux quand ils désignent le même instant, quels que
  soient leurs décalages.

L'ordre (`<`, `<=`, `>`, `>=`) n'est défini qu'à l'intérieur des sortes
ordonnables : nombre (exact, infinis compris), texte (points de code),
octets (lexicographique), jour (calendrier) et instant (chronologique).
Entre deux sortes différentes, ou pour une autre sorte, une comparaison
d'ordre vaut `UNKNOWN`. Une comparaison ne lève jamais d'exception et ne
dépend pas du contexte décimal du thread.

## 4. Conditions : logique à trois valeurs

`Field(name)` construit les conditions élémentaires : `==`, `!=`, `<`, `<=`,
`>`, `>=`, `in_(valeurs)` et `exists()`. `FieldCondition(field_name,
operator, reference)` accepte `eq`, `ne`, `lt`, `le`, `gt`, `ge`, `in`,
`exists` et les alias `neq`, `lte`, `gte` (normalisés). La référence est
validée et gelée à la construction (sinon `InvalidConditionError`) : c'est
une valeur de l'univers sans NaN ; une comparaison d'ordre demande une
référence ordonnable ; `in_` prend une liste, un tuple, un ensemble ou un
ensemble figé (une chaîne, des octets ou un mapping sont refusés) ;
`exists()` ne prend pas de référence.

Une condition s'évalue en un `Truth` : `TRUE`, `FALSE` ou `UNKNOWN` (logique
de Kleene forte). `UNKNOWN` signifie que la question n'a pas de réponse sur
ce fait :

| Feuille | `TRUE` | `FALSE` | `UNKNOWN` |
|---|---|---|---|
| `x == r` | égaux | différents | `x` absent, ou NaN en jeu |
| `x != r` | `NOT (x == r)` | | |
| `x < r` etc. | relation vraie | relation fausse | `x` absent, sortes non ordonnables entre elles, NaN |
| `x.in_(rs)` | égal à l'un des `rs` | différent de tous | `x` absent, ou aucun `TRUE` et un NaN en jeu |
| `x.exists()` | `x` présent | `x` absent | jamais |

`CompositeCondition(kind, children)` : `kind` vaut `"and"`, `"or"` ou
`"not"` (normalisé en minuscules) ; `NOT` a exactement un enfant. `&`, `|`
et `~` les construisent. Un `AND` dans un `AND` et un `OR` dans un `OR` sont
mis à plat à la construction : `a & b & c`, `a & (b & c)` et `(a & b) & c`
sont la même condition. L'évaluation suit les tables de Kleene fortes :
`AND` vaut `FALSE` dès qu'un enfant vaut `FALSE`, `TRUE` quand tous valent
`TRUE`, `UNKNOWN` sinon ; `OR` de façon duale ; `NOT` échange `TRUE` et
`FALSE` et garde `UNKNOWN`. `AND()` vaut `TRUE`, `OR()` vaut `FALSE`. Une
condition a au plus 100 niveaux (une condition de champ compte pour un
niveau ; la mise à plat n'en ajoute pas) ; une condition plus profonde lève
`InvalidConditionError` à la construction, de sorte que compilation,
évaluation, analyse et traces n'atteignent jamais la limite de récursion de
Python. `AND` s'arrête au premier enfant `FALSE` et `OR` au premier enfant
`TRUE` ;
`UNKNOWN` ne les arrête pas, et le court-circuit ne change jamais le
résultat.

Lois, vérifiées par des tests de propriétés sur des conditions et des faits
aléatoires de tout l'univers (`tests/test_p1_logic_properties.py`) :
commutativité, associativité, distributivité, absorption, De Morgan, double
négation ; `x != r` vaut `NOT (x == r)` ; pour une référence ordonnable,
exactement une des relations `<`, `==`, `>` vaut `TRUE`, sauf si toutes
valent `UNKNOWN` ; l'évaluation ne lève jamais d'exception.

Un `Truth` n'est pas un `bool` : `bool(Truth.FALSE)` lève `TypeError`. On le
compare explicitement à `Truth.TRUE` ; `&`, `|` et `~` suivent les tables de
Kleene.

Une règle ne se déclenche que si sa condition vaut `TRUE` ; une règle sans
condition vaut toujours `TRUE`. Pour écrire une condition sur un champ
facultatif, utiliser `exists()` ou limiter la portée de la règle avec
`on=` : `Field("vip").exists() & (Field("vip") == True)` vaut `FALSE`, et non
`UNKNOWN`, quand `vip` est absent.

## 5. Schémas de faits et analyse à la compilation

`FactSchema(fact_type, required=None, optional=None, extra="forbid")`
décrit le payload d'un type de fait. `required` et `optional` associent des
noms de champ à une sorte ou un tuple de sortes : `"null"`, `"bool"`,
`"number"` (jamais NaN), `"integer"` (un nombre de valeur entière finie),
`"text"`, `"bytes"`, `"uuid"`, `"day"`, `"instant"`, `"sequence"`, `"set"`,
`"mapping"`, `"any"`. `extra="forbid"` refuse un champ non déclaré ;
`extra="allow"` l'accepte avec la sorte `"any"`.

- Au début d'`evaluate()`, le fait du signal racine est vérifié par le
  schéma de son type. Une violation lève `FactSchemaError` (sous-classe
  d'`EngineRuntimeError`, avec `fact_type`, `field` et `problem`) avant toute
  règle : rien n'est évalué, consigné ni enregistré, quelle que soit la
  politique. Un fait dérivé qui viole son schéma est une erreur de la règle
  qui l'a produit.
- À `compile()`, la condition de chaque règle dont la portée `on` ne contient
  que des types de fait dotés d'un schéma est vérifiée : un champ non déclaré
  dans un schéma `extra="forbid"` lève `InvalidConditionError` avec les noms
  déclarés les plus proches ; une feuille qui ne peut jamais valoir `TRUE`,
  ou jamais valoir `FALSE`, sur les faits valides lève
  `InvalidConditionError`.
- `engine.analysis()` donne, pour chaque règle, l'ensemble des valeurs de
  vérité que sa condition peut prendre sur les faits valides de sa portée.
  L'analyse est sûre : une valeur que la condition peut prendre est toujours
  listée. Une valeur listée peut être impossible à cause de corrélations
  entre valeurs que l'analyse ne suit pas. Sans schéma couvrant, chaque champ
  peut être absent ou valoir n'importe quoi.

## 6. Évaluation et décision

On enregistre les règles (`add_rule`, ou `@rule(engine=...)`), puis on
appelle `compile()` une fois, puis `evaluate(signal)`. Ajouter une règle après
la compilation, ou un second `compile()`, lève `EngineAlreadyCompiledError` ;
`evaluate()`, `analysis()` ou `fingerprint` avant la compilation lèvent
`EngineNotCompiledError`. `add_rule` vérifie la règle (`rule_id`, priorité,
condition, portée et déclaration) et lève `DuplicateRuleError` pour un
`rule_id` déjà enregistré. `engine.rules` est un mapping en lecture seule des
règles enregistrées, dans l'ordre d'enregistrement.

**Candidates.** À `compile()`, chaque condition est évaluée une fois sur un
fait vide. Si le résultat n'est pas `FALSE`, la règle est candidate pour tout
fait de sa portée ; sinon elle est indexée sur les champs qu'elle référence,
et n'est candidate que pour un fait qui en possède un. Une condition ne
dépend que des champs qu'elle référence : une règle écartée vaut donc
`FALSE` sur ce fait. Les candidates sont exactement les règles qui peuvent
valoir `TRUE` ou `UNKNOWN`, plus certaines qui valent `FALSE`. Une règle avec
`on` est indexée sous chacun de ses types de fait : les candidates d'un fait
sont cherchées parmi les seules règles de sa portée, si bien que le coût
d'une évaluation suit le nombre de règles de la portée, pas le nombre de
règles compilées. Les candidates de la portée sont évaluées par priorité
décroissante, puis dans l'ordre d'enregistrement. Seules les candidates
figurent dans la trace : une règle hors de la portée du fait, ou écartée par
l'index, n'a pas de `RuleTrace`.

**Issues.** Chaque candidate reçoit une `RuleTrace` avec `outcome` :
`"matched"` (`TRUE` : son action s'est exécutée et ses effets, deltas et
signaux dérivés sont gardés), `"not_matched"` (`FALSE`), `"unknown"`
(`UNKNOWN` : rien ne s'exécute) ou `"error"` (la règle a levé une
exception ; `error` en donne le type et le message).

**Erreurs.** Avec `rule_error_policy="continue"`, une règle en échec est
tracée et les autres s'exécutent ; avec `"fail_fast"`, les règles restantes
du hop courant sont sautées ; avec `"fail_loud"`, `RuleEvaluationError`
(causée par l'exception d'origine) remonte à l'appelant. Une règle en échec
n'applique jamais une partie de son travail : le contexte du hop revient à
son état d'avant cette règle, même si l'action l'a modifié directement avant
de lever. Le contexte produit par une règle est gelé après elle : une valeur
impossible à geler est une erreur de cette règle.

**Cascade.** Les signaux dérivés sont traités dans l'ordre FIFO, dans le même
appel à `evaluate()` : le signal racine à la profondeur 0, ses signaux
dérivés à la profondeur 1, et ainsi de suite. Un signal dérivé qui
dépasserait `max_derived_depth` est abandonné et listé dans
`DecisionTrace.hops` avec le statut `"dropped"` ; `Decision.has_errors`
passe à `True` (avec `"fail_loud"`, `MaxDerivedDepthExceededError` remonte à
l'appelant à la place).

**Atomicité.** Pendant une cascade, chaque entité a un seul contexte de
travail : le premier hop sur une entité lit son dernier contexte enregistré
(`ContextStore.get_latest`), et les hops suivants sur la même entité
repartent du contexte de travail. `get_latest` doit renvoyer `None` ou un
`FrozenContext` de l'entité demandée ; toute autre valeur lève
`ContextCorruptionError`, quelle que soit la politique d'erreur. Les deltas
sont visibles des règles et des hops suivants de cette entité, jamais des
autres entités. À la fin de la cascade, le moteur enregistre un nouveau
contexte par entité visitée, version = version lue + 1, en un seul appel à
`ContextStore.save_all()`, qui est atomique. Si quoi que ce soit remonte à
l'appelant avant ou pendant cet appel (`StaleContextError`, `ClockError`,
`FactSchemaError`, `ContextCorruptionError`, ou `RuleEvaluationError` et
`MaxDerivedDepthExceededError` sous `"fail_loud"`), aucun contexte de la
cascade n'est enregistré : un réessai repart du même état enregistré.

**Temps.** Après les règles de chaque hop, le moteur lit `clock.now()`. La
valeur doit être un `Decimal` fini qui n'est pas antérieur à l'horodatage du
dernier contexte connu de l'entité du hop (enregistré, ou issu d'un hop
précédent de la même cascade) ; l'égalité est permise. Sinon `evaluate()`
lève `ClockError` et n'enregistre rien. Un contexte enregistré porte l'heure
du dernier hop sur son entité. Pour rejouer un historique avec une
`ManualClock` remise en arrière, utiliser un store neuf.

**Faits.** Chaque fait évalué est ajouté au store de faits au début de son
hop : le fait racine une fois son schéma vérifié, un fait dérivé quand son
hop commence. Ajouter de nouveau un `fact_id` connu remplace l'enregistrement
sans doublon. Le store de faits est le journal des faits évalués ; il ne fait
pas partie de l'enregistrement atomique, de sorte qu'un fait évalué pendant
une cascade qui échoue ensuite reste consigné.

**Décision.** `Decision` porte le `signal_id` et l'`entity_id` racines ; les
`effects` de toutes les règles déclenchées de la cascade, dans l'ordre
d'évaluation ; `context_version`, la version écrite pour l'entité racine ;
`context_versions`, la version écrite pour chaque entité visitée ;
`has_errors` (une règle a échoué ou un signal a été abandonné) ;
`has_unknowns` et `unknown_rules` (les traces des candidates dont la
condition valait `UNKNOWN`) ; et la `trace`. Une application qui doit
échouer fermé traite `has_errors or has_unknowns` comme un refus.

**Concurrence.** `ContextStore.save_all(contexts)` enregistre les contextes
d'une évaluation, au plus un par entité, de façon atomique : pour chacun, la
version doit être strictement supérieure à la version enregistrée de son
entité ; sinon rien n'est enregistré et `StaleContextError` est levée.
`save(ctx)` équivaut à `save_all([ctx])`. Le contrôle et les écritures
doivent être atomiques vis-à-vis de tout autre écrivain :
`InMemoryContextStore` tient un verrou ; un store personnalisé doit offrir la
même garantie. Un moteur sérialise ses propres évaluations par un verrou ;
deux moteurs (ou processus) qui partagent un store sont départagés par
`StaleContextError`, qui remonte toujours à l'appelant. Le moteur ne
réessaie pas : l'appelant réessaie, ce qui réexécute les règles depuis
l'état enregistré. Tout entrelacement d'évaluations qui suivent ce protocole
est sérialisable dans l'ordre de leurs enregistrements (vérification
exhaustive dans `tests/test_c3_concurrency_model.py`).

## 7. Trace et déterminisme

`DecisionTrace` porte `trace_id`, le `signal_id` et l'`entity_id` racines,
`rule_traces` et `evaluation_order` (les candidates de chaque hop, dans
l'ordre d'évaluation), `hops` et `context_version`. Une `RuleTrace` porte
`rule_id`, `outcome`, `condition_tree` (`None` pour une erreur), `hop`
(profondeur), `entity_id`, `trigger_signal_id` et `error`. Une `HopTrace`
porte `signal_id`, `entity_id`, `depth`, `parent_signal_id`, `status`
(`"evaluated"` ou `"dropped"`) et `context_version` (la version écrite pour
son entité, `None` pour un signal abandonné) ; `hops` liste chaque signal de
la cascade dans l'ordre de traitement, y compris ceux qui n'ont déclenché
aucune règle.

`ConditionTrace` est l'arbre d'évaluation : `kind` (`"field"`, `"and"`,
`"or"`, `"not"`, ou `"none"` pour une règle sans condition, décrite
`"(no condition: always true)"`), `description`, `truth`, `actual_value` (la
valeur gelée lue dans le fait ; `None` quand le champ est absent), `detail`
(pourquoi un nœud de champ vaut `UNKNOWN` : `"field 'x' is missing"`,
valeurs non ordonnables, NaN) et `children` (seulement les enfants
réellement évalués). Les descriptions sont déterministes : ensembles et
mappings sont écrits dans un ordre canonique.

`trace_id` est déterministe : un UUID version 5 calculé à partir de
l'empreinte du moteur, du `signal_id` racine et des versions écrites pour
chaque entité. `engine.fingerprint` est le SHA-256 de la partie
déclarative du moteur, écrite selon les règles d'écriture du format 1 :
configuration, schémas, et pour chaque règle dans l'ordre d'enregistrement
son genre, son `rule_id`, sa priorité, sa portée, sa condition et sa
déclaration. Ce texte est seulement haché, jamais décodé : il n'est pas
limité aux 100 niveaux qu'accepte `decode()`. Les actions des règles sont du code,
identifié par leur `rule_id`. Avec des entrées identiques, le même ordre
d'enregistrement et une horloge maîtrisée, décisions, effets, ordres,
contextes, traces et `trace_id` sont identiques, quels que soient
`PYTHONHASHSEED` et le contexte decimal du thread (sa précision, son
arrondi, ses traps ou la casse de la lettre d'exposant n'y changent rien) :
une sonde de référence est rejouée dans des processus
séparés avec plusieurs graines de hachage et comparée à une empreinte fixe,
sous Linux, macOS et Windows, CPython 3.11 à 3.14.

## 8. Immutabilité et sérialisation

`Fact`, `Effect`, `FrozenContext` et `ConditionTrace.actual_value` exposent
des valeurs gelées : mappings et listes sont des sous-classes en lecture
seule de `dict` et `list` (`isinstance` et `json.dumps` continuent de
fonctionner), les ensembles sont des `frozenset`. Toute mutation par leur
interface lève `TypeError`. Les valeurs reçues sont copiées : l'appelant
garde un objet libre. Quand un contexte passe à l'évaluation suivante, ses
valeurs sont dégelées en `dict`, `list` et `set` neufs. `copy`, `deepcopy`
et `pickle` fonctionnent et gardent les valeurs gelées.

`sinmonto.codec.encode(value)` et `decode(text)` mettent en œuvre l'encodage
canonique, format 1, spécifié dans [`codec-format.md`](./codec-format.md)
avec des vecteurs de test : texte JSON ASCII, aller-retour exact (types,
forme exacte d'un `Decimal`, signe de zéro, décalage UTC, ordre des clés),
un encodage par valeur, et `decode` refuse tout texte non canonique avec
`CodecError`.

## 9. Définitions et frontières de confiance

Ces points sont des définitions du contrat, pas des limites en attente :

- Les actions des règles sont du code de confiance, exécuté dans le
  processus du moteur : le cœur ne les isole pas. Un code du même processus
  peut toujours contourner une protection (par exemple `dict.__setitem__`
  sur un mapping gelé) ; la garantie de la section 8 porte sur l'interface
  des objets. La seule frontière contre du code hostile est l'isolation de
  processus, comme dans `sinmonto-mcp`, où l'agent gardé n'a pas accès au
  processus du garde.
- Les stores en mémoire ne sont pas persistants. `InMemoryContextStore`
  n'évince jamais un contexte : en évincer un ferait repartir son entité en
  version 1 et casserait le contrôle de version. `InMemoryFactStore` garde
  les `max_facts` faits les plus récents (100 000 par défaut), en tampon
  circulaire. Le stockage durable revient aux adaptateurs comme
  `sinmonto-sqlite`.
- Le store de faits est le journal des faits évalués (section 6), hors de
  l'enregistrement atomique des contextes.
- `trace_id` identifie une évaluation dans l'histoire d'un store de
  contextes : deux stores distincts qui partent du même état et évaluent le
  même signal avec le même moteur produisent le même `trace_id` pour la même
  décision.
- Fenêtres temporelles, machines à états et `engine.replay()` ne font pas
  partie de cette version. Un audit produit par le projet est une
  vérification interne, pas une certification par un organisme extérieur.

## 10. Tests de contrat associés

- `tests/test_p1_logic_properties.py` : lois de Kleene, dualité, évaluation
  totale, égalité et ordre, index exact.
- `tests/test_p2_codec_properties.py`, `tests/test_codec_vectors.py` :
  fidélité du codec, unicité, refus des textes non canoniques, vecteurs.
- `tests/test_p3_schema_properties.py` : justesse de l'analyse et des refus à
  la compilation.
- `tests/test_c3_concurrency_model.py` : protocole du moteur avec le store,
  entrelacements exhaustifs, moteurs concurrents.
- `tests/test_audit_2026_12_11.py` : les sondes P1 à P12 de l'audit
  mathématique du 2026-12-11.
- `tests/test_engine.py` : portée, inconnues, déclarations, schémas,
  atomicité, `trace_id`.
- `tests/test_a3_determinism.py` : empreinte de référence sous plusieurs
  graines de hachage.
- `tests/test_a4_public_api.py` : les 45 noms publics.
- `tests/test_e2_core_imports.py` : imports statiques limités à la
  bibliothèque standard, et contrôle dynamique que le cœur n'ouvre aucune
  socket, ne lance aucun processus et n'écrit aucun fichier.
