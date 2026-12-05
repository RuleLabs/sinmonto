# Utiliser Sinmonto en production

*[English version](../production.md)*

Ce guide précise les limites opérationnelles du Core. Les stores fournis en
mémoire conviennent aux tests, démonstrations et prototypes. Une application
qui a besoin de persistance durable, de rétention ou de coordination entre
processus doit fournir des adaptateurs adaptés.

## 1. Le cycle d'une évaluation

L'application enregistre les règles, appelle `compile()`, puis transmet un
`Signal` à `DecisionEngine.evaluate()`. Le moteur renvoie une `Decision` après
avoir traité la file des signaux dérivés. Les `Effect` retournés sont des
objets de données : l'application est responsable de leur exécution.

L'état mutable d'une règle vit pendant son évaluation. Les deltas de contexte
d'une règle ne sont appliqués que si elle correspond. Si une règle plante,
les mutations directes du contexte effectuées pendant cette règle sont
annulées avant de traiter l'erreur.

Le moteur enregistre un contexte à chaque hop de cascade, et non à la fin
d'une transaction globale. Une erreur sur un hop ultérieur peut donc survenir
après qu'un ou plusieurs contextes antérieurs ont déjà été enregistrés. Le
Core ne propose pas de rollback transactionnel de toute la cascade. Ce point
reste important si plusieurs entités sont touchées par le même signal.

## 2. Concurrence et `StaleContextError`

### Un même moteur

Les appels à `evaluate()` d'une même instance de `DecisionEngine` sont
sérialisés par un verrou réentrant. Cela empêche deux threads utilisant cette
instance de faire avancer simultanément le même moteur. Ce verrou n'est pas
partagé par d'autres instances, ni par d'autres processus.

### Plusieurs moteurs qui partagent un store

Le contrat de `ContextStore.save()` est de refuser une version de contexte
qui n'est pas strictement supérieure à la version déjà enregistrée pour la
même entité. `InMemoryContextStore` effectue la comparaison et l'écriture
sous un verrou. Si deux moteurs lisent la même version puis calculent le même
numéro de version suivant, un seul peut l'enregistrer ; l'autre reçoit
`StaleContextError` au lieu d'écraser silencieusement le travail concurrent.

`StaleContextError` remonte à l'appelant de `evaluate()`, quelle que soit la
politique interne de gestion des erreurs de règle. Ce n'est pas une erreur de
règle et le moteur ne la transforme pas en `RuleTrace` ordinaire. Aucun
réessai automatique n'est effectué.

### Réagir à un contexte périmé

L'appelant a deux stratégies : sérialiser lui-même les évaluations d'une
même entité (un seul écrivain par entité), ou intercepter
`StaleContextError`, relire le contexte courant et relancer l'évaluation avec
le signal concerné. Un tel réessai réexécute les règles : il faut donc que
leurs actions soient idempotentes et qu'elles n'effectuent pas elles-mêmes
d'effets externes. Préférez retourner un `Effect`, puis gérer cet effet
séparément avec une politique de déduplication adaptée à l'application.

### Ce qu'un réessai rejoue

`evaluate()` n'est pas transactionnel entre les hops : chaque hop committe son
contexte. Si un hop dérivé échoue (par exemple sous la politique `fail_loud`),
le contexte du hop 0 est déjà enregistré. Relancer le même signal rejoue alors
le hop 0 par-dessus ce contexte. Exemple figé par
`test_c1_retry_after_hop_error_replays_hop_zero` : une règle du hop 0
incrémente `n`, une règle du hop 1 lève ; après le premier appel, le contexte
est en version 1 avec `n=1` ; après le réessai, en version 2 avec `n=2`.
L'application qui relance doit donc tenir compte des contextes déjà committés,
ou concevoir ses règles pour qu'un rejeu du hop 0 soit sans conséquence.

Un store personnalisé doit implémenter lui-même le contrôle atomique de
version lors de `save()`. Un simple `get_latest()` suivi d'une écriture non
conditionnelle ne protège pas contre les mises à jour perdues.

## 3. Stores mémoire et rétention

Les stores intégrés sont en mémoire vive et ne sont pas persistants. Ils ne
survivent ni à l'arrêt du processus ni à son redémarrage. Ils ne partagent pas
leur état entre plusieurs processus.

### `InMemoryContextStore`

Le store conserve le dernier `FrozenContext` pour chaque `entity_id`. Il n'a
aucune limite de taille, aucun TTL et aucun mécanisme d'éviction. Son usage
mémoire croît donc avec le nombre d'identifiants d'entité distincts et la
taille de leurs contextes. Il est adapté aux essais, démonstrations et
prototypes, pas à une rétention de production sans politique explicite.

### `InMemoryFactStore`

Le store utilise un tampon circulaire et conserve au plus `max_facts` faits ;
la valeur par défaut est `100_000`. À saturation, le fait le plus ancien est
évincé lorsqu'un nouvel identifiant de fait est ajouté. La limite porte sur
le nombre de faits, pas sur la taille totale en octets. Remettre un fait avec
un identifiant déjà présent remplace la valeur stockée sans ajouter une
seconde position dans l'ordre du tampon.

`InMemoryFactStore` est exclu de la garantie de concurrence de la section 2.
Le moteur n'appelle que `append()`, toujours sous le verrou de son instance ;
les lectures faites par l'application ne passent pas par ce verrou. `get()` et
`query()` parcourent l'état du store sans verrou partagé avec `append()`. Un
`query()` qui concurrence des ajouts peut lever
`RuntimeError: deque mutated during iteration` ou `KeyError` ; aucune vue
cohérente n'est garantie pendant des ajouts ou des évictions, et des
`append()` concurrents venant de plusieurs moteurs ou threads ne sont pas
synchronisés non plus. L'appelant doit sérialiser ces opérations ou fournir
un `FactStore` adapté à son modèle de concurrence.

### Traces de décision

Le Core renvoie `DecisionTrace` dans chaque `Decision`, mais les stores mémoire
ne conservent pas eux-mêmes les traces de décision. La clause de rétention qui
porte sur les traces s'applique à un adaptateur qui choisit de les stocker ;
elle ne crée aucune rétention automatique dans le Core.

## 4. Causalité, cascade et erreurs

La cascade traite les signaux dérivés en FIFO. Le contexte de chaque hop est
chargé et enregistré sous l'identifiant de l'entité du signal de ce hop. Le
`Decision` final conserve l'identité du signal racine ; il agrège les effets
et traces de la cascade, mais ne renvoie pas une `Decision` séparée pour
chaque entité touchée.

La profondeur dérivée par défaut est de trois hops au maximum, en plus du hop
racine. Avec la politique interne par défaut `continue`, un signal qui
excéderait la limite est abandonné, une entrée d'erreur est ajoutée à la trace
et `Decision.has_errors` vaut `True`. La politique `fail_loud`, si elle est
activée dans la configuration interne, fait remonter
`MaxDerivedDepthExceededError`. Ces options internes ne constituent pas une
interface de configuration publique dans le constructeur courant.

`Decision.context_version` est la dernière version du contexte racine lorsque
la cascade est terminée. La trace agrégée ne comporte pas un champ
`entity_id` par `RuleTrace`, et la recette
`any(t.hop > 0 for t in decision.trace.rule_traces)` ne voit pas un signal
dérivé qui ne déclenche aucune règle candidate. Voir aussi le
[contrat du Core](./core-spec.md#4-ordre-dévaluation-et-décision).

## 5. Responsabilités de l'application

- Choisir un stockage durable et une politique de rétention si l'état doit
  survivre à un redémarrage ou croître au-delà d'un prototype.
- Définir la stratégie de concurrence entre moteurs, threads et processus.
- Rendre les actions idempotentes, notamment si l'appelant relance après
  `StaleContextError`.
- Garantir l'ordre des évaluations. Le moteur traite chaque appel à
  `evaluate()` dans l'ordre où il le reçoit ; entre plusieurs threads, le
  verrou empêche l'entrelacement mais ne fixe pas d'ordre. Les garanties de
  déterminisme supposent les mêmes signaux soumis dans le même ordre : si
  l'ordre compte pour une entité, l'application le fixe avant d'appeler le
  moteur.
- Exécuter les `Effect` après la décision et prévoir la déduplication ou les
  garanties de livraison adaptées à son système.
- Ne pas supposer qu'une cascade entière est transactionnelle ; un contexte
  enregistré lors d'un hop antérieur peut persister si un hop ultérieur échoue.
- Sérialiser l'accès à `InMemoryFactStore` lorsque des lectures et écritures
  peuvent se chevaucher, ou fournir un adaptateur thread-safe.

Le Core ne promet ni persistance durable, ni coordination distribuée, ni
exactly-once pour les effets, ni rollback atomique d'une cascade complète.
Ces garanties appartiennent à l'application et à ses adaptateurs.

## 6. Vérifications utiles

La suite de tests du dépôt couvre notamment :

- `test_c1_store_stale_save_raises`
- `test_c1_engine_two_threads_no_lost_update`
- `test_c1_two_engines_shared_store_stale_error`
- `test_c1_retry_after_hop_error_replays_hop_zero`
- `test_d1_alternating_entities_do_not_leak_context`
- `test_d1_cross_entity_cycle_stops_at_max_depth_with_trace`
- `test_c2_values_nested_mutation_raises`
- `test_c3_fact_payload_nested_mutation_raises`
- `test_e2_core_has_only_stdlib_or_internal_static_imports`
