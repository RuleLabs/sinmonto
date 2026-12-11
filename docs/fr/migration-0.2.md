# Migrer de la 0.1 à la 0.2

*[English version](../migration-0.2.md)*

Sinmonto 0.2 change le sens des conditions, les valeurs que le moteur
accepte, la forme des traces et la façon dont une cascade est enregistrée.
Chaque changement ci-dessous donne le comportement avant, le comportement
après, et ce qu'il faut faire. Le contrat complet est dans
[`core-spec.md`](./core-spec.md) ; l'encodage des valeurs est spécifié dans
[`codec-format.md`](./codec-format.md).

Ces changements viennent de l'audit mathématique du 2026-12-11 : en 0.1, un
champ absent, un NaN ou une comparaison entre types sans rapport devenait
silencieusement `False`, qu'un `NOT` transformait en `True`. La 0.2 remplace
la logique à deux valeurs par une logique à trois valeurs, ferme l'ensemble
des valeurs admises et rend une cascade atomique. En bref :

- une règle ne se déclenche que si sa condition vaut `TRUE` ; une question
  sans réponse vaut `UNKNOWN`, et la décision le dit ;
- les valeurs appartiennent à un univers fermé et sont encodées exactement
  par `sinmonto.codec` ;
- une évaluation écrit une nouvelle version par entité, toutes d'un coup, ou
  rien ;
- `trace_id` est déterministe.

## 1. Conditions : logique à trois valeurs

- **Champ absent.** Avant : une condition sur un champ absent du fait valait
  `False`, pour tout opérateur. Après : elle vaut `UNKNOWN` ; la règle ne se
  déclenche pas, sa trace a `outcome="unknown"`, et la décision a
  `has_unknowns=True` avec la règle dans `unknown_rules`. À faire : dire ce
  que signifie un champ absent. « Seulement s'il est présent » :
  `Field("x").exists() & (Field("x") > 5)` (`FALSE` quand `x` est absent).
  Limiter la règle aux faits qui portent le champ avec `on=` (section 4).
  Une application qui doit échouer fermé traite `decision.has_unknowns`
  comme `has_errors`.
- **`NOT` sur un champ absent.** Avant : `~(Field("vip") == True)` valait
  `True` sur un fait sans `vip`, donc la règle se déclenchait. Après :
  `NOT UNKNOWN` vaut `UNKNOWN` ; la règle ne se déclenche pas. À faire :
  écrire le cas explicitement, par exemple
  `~Field("vip").exists() | (Field("vip") != True)` (« absent ou pas
  vrai »).
- **`!=`.** Avant : le `!=` de Python (`nan != 5` valait `True` ; un champ
  absent valait `False`). Après : `x != r` vaut exactement `NOT (x == r)` :
  `UNKNOWN` quand `x` est absent ou qu'un NaN est en jeu.
- **Types.** Avant : égalité et ordre de Python ; un `TypeError` pendant une
  comparaison (`"abc" > 5`) devenait `False`, et `True == 1` valait `True`.
  Après : deux valeurs de sortes différentes sont différentes
  (`True == 1` vaut `FALSE`) ; une comparaison d'ordre entre sortes
  différentes, ou sur une sorte sans ordre (`None`, booléens, UUID,
  séquences, ensembles, mappings), vaut `UNKNOWN`. Les nombres se comparent
  par leur valeur exacte entre `int`, `float` et `Decimal` ; jours et
  instants se comparent chronologiquement.
- **NaN.** Avant : `False` pour `==`, `<`..., `True` pour `!=`. Après : toute
  comparaison qui implique un NaN vaut `UNKNOWN`. Une référence NaN est
  refusée à la construction.
- **Références.** Avant : n'importe quel objet pouvait servir de référence,
  et `Field("c").in_("abc")` testait l'appartenance aux caractères de la
  chaîne. Après : une référence est une valeur de l'univers (section 2) sans
  NaN ; `in_()` prend une liste, un tuple, un ensemble ou un ensemble figé
  (une chaîne, des octets ou un mapping lèvent `InvalidConditionError`) ;
  une comparaison d'ordre demande une référence ordonnable
  (`Field("x") > None` lève `InvalidConditionError`).
- **Nouvel opérateur.** `Field("x").exists()`
  (`FieldCondition(nom, "exists")`) : `TRUE` quand le champ est présent,
  `FALSE` quand il est absent, jamais `UNKNOWN`.
- **Mise à plat.** Avant : `a & b & c` était un `AND` imbriqué dans un `AND`,
  y compris dans la trace. Après : un seul `AND` à trois enfants ;
  `a & (b & c)` est la même condition. Adapter le code qui parcourt
  `children`.
- **Profondeur.** Avant : aucune borne ; une condition imbriquée sur un
  millier de niveaux échouait avec `RecursionError`. Après : une condition a
  au plus 100 niveaux (une condition de champ compte pour un niveau) ; une
  condition plus profonde lève `InvalidConditionError` à la construction.
- **Résultats.** `ConditionTrace.result` (booléen) devient
  `ConditionTrace.truth` (`Truth.TRUE`, `Truth.FALSE` ou `Truth.UNKNOWN`), et
  `ConditionTrace.detail` explique un nœud de champ `UNKNOWN`
  (`"field 'x' is missing"`). `EvaluationResult.matched` (booléen) devient
  `EvaluationResult.truth`. Un `Truth` n'est pas un booléen :
  `if trace.truth:` lève `TypeError` ; écrire
  `if trace.truth is Truth.TRUE:`. `Truth.value` vaut `"true"`, `"false"` ou
  `"unknown"`.

## 2. Valeurs : un univers fermé

- **Valeurs admises.** Avant : n'importe quel objet pouvait figurer dans un
  payload ou un contexte ; les objets hors des conteneurs natifs étaient
  copiés mais pas gelés. Après : les feuilles sont `None`, `bool`, `int` (au
  plus 2000 bits), `float`, `Decimal`, `str`, `bytes`, `uuid.UUID`,
  `datetime.date` et `datetime.datetime` avec fuseau, de ces types exacts
  (une sous-classe, comme un membre d'`IntEnum` ou une sous-classe de `str`,
  est refusée) ; les conteneurs sont tout mapping, `list`, `tuple`, `set` et
  `frozenset`. Tout le reste lève `TypeError` avec le chemin de la valeur
  (`payload['order']['items'][2]`). À faire : convertir vos objets en ces
  valeurs avant de construire un `Fact` ou d'écrire une clé de contexte (une
  énumération en sa `.value`, une dataclass en `dict`).
- **Dates.** Une `datetime` sans fuseau lève `ValueError`. Une `datetime`
  avec fuseau est conservée avec le décalage UTC fixe valable à cet instant :
  le nom du fuseau (`Europe/Paris`) n'est pas conservé, le décalage l'est.
- **Ensembles et clés.** Un NaN comme élément d'ensemble ou clé de mapping
  lève `ValueError` ; deux clés qui deviennent égales une fois gelées lèvent
  `ValueError`.
- **Faits, signaux, effets.** Les champs sont vérifiés à la construction :
  `fact_id` et `signal_id` sont des `uuid.UUID`, `entity_id`, `fact_type`,
  `signal_type` et `effect_type` des chaînes non vides, les horodatages des
  `Decimal` finis (avant : un horodatage n'était pas vérifié). Un mauvais
  type lève `TypeError`, une mauvaise valeur `ValueError`.
- **Sérialisation.** Avant : l'encodeur interne `_EngineJSONEncoder`
  transformait `Decimal`, `UUID` et `bytes` en objets étiquetés et ne gérait
  pas les ensembles. Après : `sinmonto.codec.encode(valeur)` et
  `decode(texte)` encodent toute valeur de l'univers en texte JSON canonique
  avec un aller-retour exact (types, `Decimal` exact, signe de zéro,
  décalage UTC, ordre des clés, ensembles) ; le format est spécifié avec des
  vecteurs de test dans [`codec-format.md`](./codec-format.md). Décisions et
  traces ne sont pas des valeurs : construire l'enregistrement voulu à partir
  de leurs champs (`Truth.value`, `str(uuid)`, `codec.encode(actual_value)`).

## 3. Configuration du moteur

- **`EngineConfig`.** Avant : configuration par le dictionnaire interne
  `engine._config`. Après : `DecisionEngine(config=EngineConfig(
  rule_error_policy="fail_loud", max_derived_depth=5))` ; une valeur invalide
  lève `EngineConfigurationError`.
- **Priorités.** Avant : toute valeur comparable. Après : un `int` (pas un
  `bool`) entre -2^63 et 2^63 - 1 ; toute autre valeur lève
  `EngineConfigurationError` à la construction ou à l'enregistrement de la
  règle.
- **`ContextStore`.** Avant : un store personnalisé implémentait
  `get_latest()` et `save()`. Après : il implémente `get_latest()` et
  `save_all(contextes)`, qui enregistre les contextes d'une évaluation de
  façon atomique (tout ou rien, `StaleContextError` si une version n'est pas
  strictement supérieure à celle enregistrée) ; `save(ctx)` est fourni et
  appelle `save_all([ctx])`. Un store 0.1 qui ne définit que `save()` ne
  peut plus être instancié. `get_latest()` doit renvoyer `None` ou un
  `FrozenContext` de l'entité demandée ; toute autre valeur lève
  `ContextCorruptionError` et rien n'est enregistré.
- **`EvaluationContext.commit()`** est retiré : le moteur construit lui-même
  les `FrozenContext` à la fin de la cascade.
  `EvaluationContext.base_version` donne la version de départ de
  l'évaluation.
- **`FactStore`.** Ajouter de nouveau un `fact_id` connu remplace le fait
  enregistré, sans doublon. Chaque fait évalué est ajouté au début de son hop
  (le fait racine après la vérification de son schéma).

## 4. Nouveautés de la 0.2 : portées, déclarations, schémas

Ce sont des ajouts ; le code 0.1 qui ne les utilise pas n'est pas concerné.

- **Portée.** `Rule(..., on="tool_call")` ne rend une règle candidate que
  pour les faits de ce type (`on_signal=` fait de même pour les types de
  signal). Les règles avec `on` sont indexées par type de fait : une
  évaluation ne regarde que les règles de la portée du fait. C'est le moyen
  le plus simple de garder `UNKNOWN` hors des décisions dans un moteur qui
  tient des règles pour plusieurs sortes de faits.
- **Déclarations.** `emits=` (types d'effet), `writes=` (clés de contexte)
  et `derives=` (signaux dérivés permis ou non) déclarent ce qu'une règle
  peut produire ; le moteur les vérifie à chaque déclenchement, et une
  violation est une `InvalidEffectError` de cette règle.
- **Schémas.** `DecisionEngine(schemas=[FactSchema("tool_call",
  required={"tool": "text"}, optional={"risk": "text"})])` : un fait racine
  qui viole son schéma lève `FactSchemaError` avant toute règle. À
  `compile()`, pour une règle dont tous les types de `on` ont un schéma, une
  condition sur un champ non déclaré, ou une feuille qui ne peut jamais
  valoir `TRUE` (ou jamais `FALSE`) sur les faits valides, lève
  `InvalidConditionError`. `engine.analysis()` liste les valeurs de vérité
  que chaque condition peut prendre.

## 5. Cascade et versions

- **Une version par entité.** Avant : chaque hop enregistrait son contexte,
  si bien qu'une entité visitée par trois hops avançait de trois versions.
  Après : une évaluation écrit une nouvelle version par entité visitée, quel
  que soit le nombre de hops. `Decision.context_versions` associe à chaque
  entité visitée la version écrite ; `Decision.context_version` est celle de
  l'entité racine.
- **Atomicité.** Avant : un échec à un hop ultérieur laissait enregistrés les
  contextes des hops précédents, et un réessai rejouait le hop 0 par-dessus.
  Après : les contextes de la cascade sont enregistrés en un seul
  `save_all()` à la fin ; si une exception remonte à l'appelant
  (`StaleContextError`, `ClockError`, `FactSchemaError`, ou une erreur de
  règle sous `fail_loud`), rien n'est enregistré et un réessai repart du même
  état enregistré.
- **Signaux abandonnés.** Avant : un signal dérivé au-delà de
  `max_derived_depth` produisait une pseudo-trace de règle avec
  `rule_id="__max_derived_depth__"`. Après : il figure dans
  `DecisionTrace.hops` avec `status="dropped"` ; `Decision.has_errors` vaut
  toujours `True`, et `fail_loud` lève toujours
  `MaxDerivedDepthExceededError`.

## 6. Traces et décisions

- **`RuleTrace`.** `matched` (booléen) devient `outcome` : `"matched"`,
  `"not_matched"`, `"unknown"` ou `"error"`. `entity_id` (l'entité du hop)
  et `error` (`"TypeName: message"` pour une règle en échec) sont ajoutés ;
  `duration_ms` (toujours nul) est retiré. Pour une erreur, `condition_tree`
  vaut `None` (avant : un nœud de condition de genre `"error"`). L'ordre des
  champs change : construire les traces par mots-clés si vous les
  construisez vous-même.
- **`DecisionTrace.hops`** liste chaque signal de la cascade (`HopTrace` :
  `signal_id`, `entity_id`, `depth`, `parent_signal_id`, `status`,
  `context_version`), y compris les hops où aucune règle ne s'est
  déclenchée. Il remplace la recette 0.1
  `any(t.hop > 0 for t in rule_traces)`.
- **`Decision.has_unknowns` et `Decision.unknown_rules`** sont ajoutés
  (section 1).
- **`trace_id`.** Avant : un UUID aléatoire, exclu du déterminisme. Après :
  un UUID version 5 calculé à partir d'`engine.fingerprint`, du `signal_id`
  racine et des versions écrites ; la même évaluation depuis le même état
  enregistré donne le même `trace_id`.
- **Règles personnalisées.** Un `Evaluable` autre que `Rule` renvoie un
  `EvaluationResult` dont `truth` est un `Truth` ; le moteur vérifie qu'un
  résultat qui n'est pas `TRUE` ne porte ni effet, ni signal dérivé, ni
  delta, et que la trace de condition s'accorde avec `truth`.

## 7. Surface publique

`sinmonto.__all__` passe de 39 à 45 noms : `Truth`, `HopTrace`,
`FactSchema`, `FactSchemaError`, `EngineConfig` et le module `codec` sont
ajoutés. Rien n'est retiré de `__all__` ; `EvaluationContext.commit()` et les
champs listés plus haut le sont.

## 8. Liste de vérification

1. Chercher dans vos conditions les champs qui peuvent manquer ; ajouter
   `exists()`, limiter la règle avec `on=`, ou décider qu'`UNKNOWN` est un
   refus.
2. Remplacer `trace.result` et `trace.matched` par `trace.truth` et
   `trace.outcome` ; retirer `duration_ms`.
3. Vérifier les valeurs mises dans les payloads et les contextes : types
   exacts, datetimes avec fuseau, pas d'objets personnalisés.
4. Remplacer `engine._config[...]` par `EngineConfig`, et tout
   `ContextStore.save()` personnalisé par un `save_all()` atomique.
5. Si vous réessayiez après une cascade partielle, retirer la compensation :
   une évaluation en échec n'enregistre rien.
6. Sérialiser les valeurs avec `sinmonto.codec`.
7. Traiter `has_errors or has_unknowns` comme un refus là où une décision
   doit échouer fermé.
