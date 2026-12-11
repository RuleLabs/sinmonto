# Utiliser Sinmonto en production

*[English version](../production.md)*

Ce guide expose ce que le Core garantit en exploitation et ce qui reste à
l'application. Les stores en mémoire fournis conviennent aux tests, aux
démonstrations et aux prototypes. Une application qui a besoin de
persistance durable, de rétention ou de coordination entre processus fournit
des adaptateurs adaptés, comme `sinmonto-sqlite`.

## 1. Le cycle d'une évaluation

L'application enregistre les règles, appelle `compile()`, puis passe un
`Signal` à `DecisionEngine.evaluate()`. Le moteur traite le signal et sa
cascade de signaux dérivés, enregistre les contextes et renvoie une
`Decision`. Les objets `Effect` renvoyés sont des données : l'application
les exécute.

Pendant la cascade, chaque entité a un seul contexte de travail. Les
modifications de contexte d'une règle ne sont gardées que si sa condition
vaut `TRUE` et qu'elle se termine ; si elle échoue, toutes ses modifications
sont annulées avant le traitement de l'erreur. À la fin de la cascade, le
moteur enregistre une nouvelle version par entité visitée, en un seul appel
à `ContextStore.save_all()`, qui les enregistre toutes ou aucune. Si une
exception remonte à l'appelant avant ou pendant cet appel
(`StaleContextError`, `ClockError`, `FactSchemaError`, ou une erreur de
règle sous `fail_loud`), aucun contexte de l'évaluation n'est enregistré.

Le store de faits est le journal des faits évalués : chaque fait est ajouté
au début de son hop, et y reste si l'évaluation échoue ensuite. Il ne fait
pas partie de l'enregistrement atomique des contextes.

## 2. Concurrence et `StaleContextError`

### Un seul moteur

Les appels à `evaluate()` sur une instance de `DecisionEngine` sont
sérialisés par un verrou réentrant. Ce verrou n'est partagé ni par les autres
instances ni par les autres processus.

### Plusieurs moteurs partageant un store

Le contrat de `ContextStore.save_all()` est d'enregistrer les contextes
d'une évaluation de façon atomique, et de refuser l'enregistrement entier si
une version n'est pas strictement supérieure à la version déjà enregistrée
pour son entité. `InMemoryContextStore` fait le contrôle et les écritures
sous un verrou. Si deux moteurs lisent la même version d'une entité, un seul
peut enregistrer la version suivante ; l'autre reçoit `StaleContextError`
au lieu d'écraser en silence le travail concurrent, et n'enregistre rien,
pour aucune entité.

`StaleContextError` remonte à l'appelant d'`evaluate()`, quelle que soit la
politique d'erreur des règles. Ce n'est pas une erreur de règle et le moteur
ne réessaie pas. Le dépôt vérifie ce protocole de façon exhaustive : tout
entrelacement de trois évaluations qui se chevauchent, et de deux cascades
qui se chevauchent sur deux entités, équivaut à les exécuter l'une après
l'autre dans l'ordre de leurs enregistrements.

### Réagir à un contexte périmé

L'appelant a deux stratégies : sérialiser lui-même les évaluations d'une
entité (un seul écrivain par entité), ou intercepter `StaleContextError` et
évaluer de nouveau le signal. Une évaluation en échec n'enregistre rien : un
réessai repart donc de l'état enregistré, comme si la tentative échouée
n'avait pas eu lieu. Le réessai réexécute les règles : leurs actions ne
doivent pas produire elles-mêmes d'effets externes. Renvoyer un `Effect`,
puis le traiter après la décision avec une politique de déduplication
adaptée à l'application.

### Un store personnalisé

Un store personnalisé met lui-même en œuvre le contrôle atomique des
versions dans `save_all()`, pour chaque contexte de l'appel : dans une base
SQL, une transaction qui verrouille les lignes ou la base, lit les versions
enregistrées et écrit tous les contextes ou aucun. Un `get_latest()` suivi
d'une écriture inconditionnelle ne protège pas contre les mises à jour
perdues.

`get_latest(entity_id)` renvoie `None` ou le dernier `FrozenContext` de
cette entité. Toute autre réponse, comme le contexte d'une autre entité
après une mauvaise clé dans un cache, lève `ContextCorruptionError`, quelle
que soit la politique d'erreur : le moteur arrête l'évaluation et
n'enregistre rien, plutôt que de décider sur l'état d'une autre entité.

## 3. Stores en mémoire et rétention

Les stores intégrés vivent en RAM et ne sont pas persistants. Ils ne
survivent ni à l'arrêt du processus ni à son redémarrage. Ils ne partagent
pas leur état entre plusieurs processus.

### `InMemoryContextStore`

Le store garde le dernier `FrozenContext` de chaque `entity_id`, sans
plafond, sans TTL et sans éviction : évincer un contexte ferait repartir son
entité en version 1 et casserait le contrôle de version qui empêche les
mises à jour perdues. Sa mémoire croît avec le nombre d'entités distinctes et
la taille de leurs contextes. La rétention est une politique d'un store
durable.

### `InMemoryFactStore`

Le store garde au plus `max_facts` faits (100 000 par défaut) dans un tampon
circulaire : plein, il évince le fait le plus ancien. La limite porte sur le
nombre de faits, pas sur leur taille en octets. Ajouter de nouveau un
`fact_id` connu remplace le fait enregistré sans seconde position. Chaque
opération tient le verrou du store, de sorte que `get()` et `query()` voient
un état cohérent pendant que d'autres threads ajoutent des faits. `query()`
parcourt les faits dans l'ordre d'insertion : il sert aux tests et aux
prototypes, pas de base analytique.

### Traces de décision

Le Core renvoie une `DecisionTrace` dans chaque `Decision` ; les stores ne
conservent pas de traces. Les conserver, et pour combien de temps, revient à
l'application.

## 4. Causalité, cascade et erreurs

La cascade traite les signaux dérivés dans l'ordre FIFO. Chaque hop
travaille sur le contexte de l'entité de son signal ; les deltas d'un hop
sont visibles des hops suivants de la même entité, jamais des autres
entités. La `Decision` garde l'identité du signal racine et agrège les effets
et les traces de toute la cascade. `Decision.context_versions` donne la
version écrite pour chaque entité, chaque `RuleTrace` porte l'`entity_id` de
son hop, et `DecisionTrace.hops` liste chaque signal de la cascade, y compris
ceux où aucune règle ne s'est déclenchée.

La profondeur dérivée est d'au plus `max_derived_depth` hops au-delà de la
racine (3 par défaut, réglable avec `EngineConfig`). Avec les politiques
`continue` et `fail_fast`, un signal qui la dépasserait est abandonné, listé
dans `hops` avec le statut `"dropped"`, et `Decision.has_errors` vaut
`True`. Avec `fail_loud`, `MaxDerivedDepthExceededError` remonte à
l'appelant et rien n'est enregistré.

Une règle dont la condition vaut `UNKNOWN` ne se déclenche pas ;
`Decision.has_unknowns` et `Decision.unknown_rules` le signalent. Un
garde-fou qui doit échouer fermé refuse quand `has_errors or has_unknowns`
est vrai.

## 5. Responsabilités de l'application

- Choisir un stockage durable et une politique de rétention si l'état doit
  survivre à un redémarrage ou dépasser le stade du prototype.
- Définir la stratégie de concurrence entre moteurs, threads et processus,
  et réessayer après `StaleContextError` quand c'est approprié.
- Garder les actions sans effet externe, pour qu'un réessai soit sûr.
- Garantir l'ordre des évaluations. Le moteur traite chaque appel à
  `evaluate()` dans l'ordre où il le reçoit ; entre plusieurs threads, le
  verrou empêche l'entrelacement mais ne fixe pas un ordre. Les garanties de
  déterminisme supposent les mêmes signaux soumis dans le même ordre : si
  l'ordre compte pour une entité, l'application le fixe avant d'appeler le
  moteur.
- Exécuter les objets `Effect` après la décision, avec les garanties de
  déduplication ou de livraison adaptées à son système.
- Décider ce que signifie une condition `UNKNOWN` pour chaque décision :
  refuser, demander à un humain, ou accepter.
- Injecter une horloge qui ne recule pas pour une entité.

Le Core garantit que les contextes d'une évaluation sont enregistrés
ensemble ou pas du tout, avec un store dont `save_all()` respecte son
contrat. Il ne promet ni persistance durable, ni coordination distribuée, ni
effets exécutés exactement une fois : ces garanties reviennent à
l'application et à ses adaptateurs.

## 6. Vérifications utiles

La suite de tests du dépôt couvre notamment :

- `test_c1_store_stale_save_raises`
- `test_c1_engine_two_threads_no_lost_update`
- `test_c1_two_engines_shared_store_stale_error`
- `test_c1_retry_after_hop_error_is_idempotent`
- `test_c3_nothing_is_saved_when_an_error_reaches_the_caller`
- `test_c3_every_interleaving_of_three_evaluators_is_serializable`
- `test_c3_concurrent_engines_with_retry_lose_no_update`
- `test_save_all_is_all_or_nothing`
- `test_d1_alternating_entities_do_not_leak_context`
- `test_d1_cross_entity_cycle_stops_at_max_depth_with_trace`
- `test_c1_fact_store_query_is_isolated_from_append`
- `test_c2_values_nested_mutation_raises`
- `test_e2_core_runs_without_network_processes_or_file_writes`
