# Benchmark 0.2.0

*[English version](../../benchmarks/latest.md)*

Des chiffres mesurés, pas des estimations. Ils viennent de
`scripts/benchmark.py`, lancé depuis la racine du dépôt ; le script écrit
`benchmark_results.json` avec son environnement. Une autre machine donnera
d'autres valeurs absolues : la forme des courbes est portable, les
microsecondes ne le sont pas.

## Environnement et méthode

- CPython 3.13.18, 4 vCPU, Linux x86_64, machine partagée (environnement
  cloud).
- Chaque valeur est la médiane de 15 exécutions complètes du script. Chaque
  manche exécute la 0.2.0, la 0.1.0, puis de nouveau la 0.1.0, dans un ordre
  qui alterne d'une manche à l'autre. Une comparaison avec la 0.1.0 est la
  médiane des rapports par manche ; la seconde exécution de la 0.1.0 mesure le
  bruit de la machine (contrôle A/A, dernière section).
- Code mesuré : `sinmonto/` au commit `09b6a87` ; la 0.1.0 au commit
  `d31a827`, avec le même script.
- Les scénarios sont les mêmes pour les deux versions, à une différence près :
  en 0.2.0, une comparaison sur un champ absent vaut `UNKNOWN`, donc les
  règles indexées s'écrivent `Field(f).exists() & (Field(f) >= 0)` ; en 0.1.0,
  elles s'écrivent `Field(f) >= 0` (un champ absent rendait la comparaison
  fausse, et `exists()` n'existait pas).

## Évaluation et rôle de l'index

Un fait, `n` règles compilées. *Indexées* : une règle concerne le fait, les
autres testent, derrière `exists()`, des champs que le fait n'a pas. *Portée*
: une règle a le type du fait dans sa portée (`on=`), les autres ont d'autres
types. *Toutes candidates* : chaque règle est candidate et se déclenche.
*Champs absents* : chaque règle teste un champ sans `exists()`, et le fait n'a
que le champ de la première : les autres valent `UNKNOWN`.

| Règles | Indexées | Portée | Toutes candidates | Champs absents |
|---:|---:|---:|---:|---:|
| 1 | 23,0 µs | 21,0 µs | 20,4 µs | 20,5 µs |
| 10 | 22,9 µs | 20,8 µs | 47,4 µs | 37,6 µs |
| 50 | 22,4 µs | 20,7 µs | 157 µs | 102 µs |
| 100 | 22,7 µs | 20,3 µs | 294 µs | 181 µs |
| 500 | 22,5 µs | 21,0 µs | 1 431 µs | 858 µs |
| 1 000 | 22,8 µs | 21,7 µs | 3 022 µs | 1 813 µs |

Avec l'index ou une portée, le coût suit le nombre de règles candidates, pas
le nombre de règles compilées : avec 1 000 règles, une évaluation coûte 22,8
µs, comme avec une seule. Chaque candidate qui se déclenche ajoute environ 3,0
µs. Une comparaison sans `exists()` sur un champ qu'un fait peut ne pas avoir
rend sa règle candidate pour tout fait : elle est évaluée, environ 1,8 µs
chacune, et signalée `UNKNOWN` dans `Decision.unknown_rules` au lieu d'être
tenue pour fausse. `exists()` ou `on=` tient une telle règle à l'écart des
faits qui ne la concernent pas.

## Actions (20 règles déclenchées)

| Retour de l'action | Médiane |
|---|---:|
| `None` | 74,6 µs |
| `Effect` | 116 µs |
| delta de contexte | 96,6 µs |

## Cascade de signaux dérivés

| Profondeur | Hops | Médiane |
|---:|---:|---:|
| 0 | 1 | 19,5 µs |
| 1 | 2 | 36,8 µs |
| 2 | 3 | 50,0 µs |
| 3 | 4 | 62,5 µs |
| 5 | 6 | 85,2 µs |
| 8 | 9 | 118 µs |
| 10 | 11 | 140 µs |

| Profondeur × branchement | Évaluations de règle | Médiane |
|---:|---:|---:|
| 3 × 2 | 15 | 179 µs |
| 4 × 2 | 31 | 352 µs |
| 5 × 2 | 63 | 714 µs |
| 4 × 3 | 121 | 1 316 µs |
| 6 × 2 | 127 | 1 427 µs |

Une cascade linéaire coûte un hop de plus à chaque niveau ; le branchement
croît avec la taille du graphe de signaux, que l'application maîtrise. Toute
la cascade est enregistrée une fois, à la fin, en un seul `save_all()`
atomique.

## Politique d'erreur (une règle qui lève)

| Politique | Médiane |
|---|---:|
| `continue` | 15,4 µs |
| `fail_fast` | 15,2 µs |
| `fail_loud` | 5,3 µs |

`fail_loud` arrête l'évaluation à la première exception et n'enregistre rien ;
`continue` et `fail_fast` tracent l'erreur et assemblent une `Decision`
complète.

## `InMemoryFactStore.query()` (une entité)

| Faits stockés | Médiane |
|---:|---:|
| 1 000 | 62,7 µs |
| 5 000 | 334 µs |
| 10 000 | 707 µs |
| 50 000 | 3 956 µs |
| 100 000 | 8 123 µs |

Parcours linéaire, sans index par entité : le store en mémoire sert aux tests,
démos et prototypes, pas de base analytique (voir
[`production.md`](../production.md)).

## Compilation

| Règles | Médiane (création des règles et `compile()`) |
|---:|---:|
| 1 | 24,1 µs |
| 10 | 107 µs |
| 100 | 920 µs |
| 1 000 | 9 532 µs |
| 5 000 | 51 467 µs |

La compilation coûte environ 9,5 µs par règle (1,1 µs en 0.1.0). Elle vérifie
chaque règle et la valeur de référence de chaque condition, évalue chaque
condition une fois sur le fait vide pour construire l'index exact, mène
l'analyse de la section 5 de la [spécification](../core-spec.md) et calcule
l'empreinte : le SHA-256 de la description canonique de toutes les règles.
Elle se paie une fois, au démarrage du moteur : 9 532 µs pour 1 000 règles.

## Comparaison avec une boucle Python nue

| Règles | Boucle nue | Sinmonto | Rapport |
|---:|---:|---:|---:|
| 1 | 0,11 µs | 20,5 µs | ×191 |
| 10 | 0,29 µs | 47,3 µs | ×165 |
| 50 | 0,98 µs | 159 µs | ×162 |
| 100 | 1,9 µs | 297 µs | ×158 |
| 500 | 7,7 µs | 1 431 µs | ×187 |
| 1 000 | 14,6 µs | 2 991 µs | ×205 |

La boucle nue ne fait presque rien : ni trace, ni `Fact`, ni contexte, ni
validation. Le rapport mesure le prix de ces garanties, pas une comparaison
avec un autre moteur de règles.

## Mémoire

| Évaluations | Pic `tracemalloc` |
|---:|---:|
| 500 | 393 Kio |
| 1 000 | 714 Kio |
| 2 000 | 1 375 Kio |

La croissance vient des faits et du dernier contexte gardé par entité dans les
stores en mémoire (rétention : voir [`production.md`](../production.md)).

## Face à la 0.1.0

Chaque exécution de la 0.2.0 est appariée à l'exécution de la 0.1.0 de la même
manche ; *Rapport* est la médiane des rapports par manche, 0.2.0 / 0.1.0.
*A/A* compare de la même façon les deux exécutions de la 0.1.0 de chaque
manche : il donne le bruit de la machine.

| Scénario | Taille | 0.1.0 | 0.2.0 | Rapport | A/A |
|---|---:|---:|---:|---:|---:|
| `eval_selective_index` | 1 | 10,1 µs | 23,0 µs | ×2,27 | ×1,00 |
| `eval_selective_index` | 10 | 10,4 µs | 22,9 µs | ×2,23 | ×1,00 |
| `eval_selective_index` | 50 | 10,7 µs | 22,4 µs | ×2,11 | ×1,02 |
| `eval_selective_index` | 100 | 11,6 µs | 22,7 µs | ×1,92 | ×0,99 |
| `eval_selective_index` | 500 | 17,0 µs | 22,5 µs | ×1,34 | ×1,00 |
| `eval_selective_index` | 1 000 | 23,9 µs | 22,8 µs | ×0,95 | ×1,04 |
| `eval_all_candidates` | 1 | 10,1 µs | 20,4 µs | ×2,01 | ×1,00 |
| `eval_all_candidates` | 10 | 28,3 µs | 47,4 µs | ×1,67 | ×1,00 |
| `eval_all_candidates` | 50 | 106 µs | 157 µs | ×1,47 | ×1,00 |
| `eval_all_candidates` | 100 | 205 µs | 294 µs | ×1,43 | ×1,00 |
| `eval_all_candidates` | 500 | 994 µs | 1 431 µs | ×1,42 | ×1,01 |
| `eval_all_candidates` | 1 000 | 2 075 µs | 3 022 µs | ×1,44 | ×1,00 |
| `action_none` | 20 | 47,6 µs | 74,6 µs | ×1,58 | ×0,98 |
| `action_effect` | 20 | 81,7 µs | 116 µs | ×1,41 | ×1,01 |
| `action_context` | 20 | 80,0 µs | 96,6 µs | ×1,20 | ×0,99 |
| `cascade_linear` | 0 | 9,6 µs | 19,5 µs | ×2,05 | ×1,00 |
| `cascade_linear` | 1 | 19,8 µs | 36,8 µs | ×1,86 | ×1,00 |
| `cascade_linear` | 2 | 30,3 µs | 50,0 µs | ×1,65 | ×1,01 |
| `cascade_linear` | 3 | 40,7 µs | 62,5 µs | ×1,54 | ×1,00 |
| `cascade_linear` | 5 | 61,0 µs | 85,2 µs | ×1,39 | ×1,00 |
| `cascade_linear` | 8 | 89,0 µs | 118 µs | ×1,31 | ×0,99 |
| `cascade_linear` | 10 | 110 µs | 140 µs | ×1,28 | ×1,01 |
| `cascade_branching` | 3 × 2 | 146 µs | 179 µs | ×1,21 | ×0,99 |
| `cascade_branching` | 4 × 2 | 304 µs | 352 µs | ×1,16 | ×1,01 |
| `cascade_branching` | 5 × 2 | 632 µs | 714 µs | ×1,14 | ×1,01 |
| `cascade_branching` | 4 × 3 | 1 192 µs | 1 316 µs | ×1,09 | ×1,01 |
| `cascade_branching` | 6 × 2 | 1 270 µs | 1 427 µs | ×1,12 | ×1,00 |
| `error_policy` | `continue` | 11,2 µs | 15,4 µs | ×1,38 | ×1,01 |
| `error_policy` | `fail_fast` | 11,0 µs | 15,2 µs | ×1,38 | ×1,02 |
| `error_policy` | `fail_loud` | 3,3 µs | 5,3 µs | ×1,61 | ×1,04 |
| `factstore_query` | 1 000 | 58,8 µs | 62,7 µs | ×1,06 | ×1,02 |
| `factstore_query` | 5 000 | 305 µs | 334 µs | ×1,08 | ×1,03 |
| `factstore_query` | 10 000 | 652 µs | 707 µs | ×1,05 | ×1,02 |
| `factstore_query` | 50 000 | 3 719 µs | 3 956 µs | ×1,07 | ×1,01 |
| `factstore_query` | 100 000 | 7 774 µs | 8 123 µs | ×1,08 | ×1,04 |
| `compile` | 1 | 1,9 µs | 24,1 µs | ×13,4 | ×1,04 |
| `compile` | 10 | 11,0 µs | 107 µs | ×9,68 | ×1,01 |
| `compile` | 100 | 101 µs | 920 µs | ×9,19 | ×1,01 |
| `compile` | 1 000 | 1 126 µs | 9 532 µs | ×8,46 | ×0,98 |
| `compile` | 5 000 | 5 813 µs | 51 467 µs | ×8,93 | ×0,99 |
| `memory_after_evaluations` | 500 | 365 Kio | 393 Kio | ×1,08 | ×1,00 |
| `memory_after_evaluations` | 1 000 | 662 Kio | 714 Kio | ×1,08 | ×1,00 |
| `memory_after_evaluations` | 2 000 | 1 299 Kio | 1 375 Kio | ×1,06 | ×1,00 |

La colonne A/A reste entre ×0,98 et ×1,04 : un écart plus grand vient du code,
pas de la machine. D'où viennent les écarts :

- **Un coût fixe par évaluation** : 20,4 µs avec une règle, contre 10,1 µs.
  Chaque évaluation journalise désormais ses hops, vérifie ce que renvoie le
  store de contextes, construit les nouveaux contextes et les enregistre en un
  seul `save_all()` atomique, et calcule le `trace_id` déterministe, un
  hachage là où la 0.1.0 tirait un UUID au hasard. Ce coût ne croît pas avec
  le nombre de règles : avec l'index, la 0.2.0 évalue une candidate parmi
  1 000 règles en 22,8 µs, contre 23,9 µs pour la 0.1.0, qui parcourait tout
  l'ordre d'enregistrement.
- **Un coût par candidate** : environ 3,0 µs par règle qui se déclenche,
  contre 2,1 µs (×1,45). Chaque feuille est évaluée en logique à trois
  valeurs, avec une comparaison exacte entre types de nombres, et après chaque
  règle qui se déclenche le contexte est gelé de nouveau : c'est ce qui permet
  au moteur de vérifier les écritures déclarées et de restaurer exactement le
  contexte quand une règle échoue.
- **La compilation** : ×8,46, payée une fois, au démarrage du moteur (voir
  Compilation plus haut).
- **`InMemoryFactStore.query()`** : +5 à +8 %. Le parcours copie la liste des
  faits sous le verrou qui l'isole d'un `append()` concurrent.
- **La mémoire** : +6 à +8 %. La fenêtre mesurée comprend la construction du
  moteur, qui garde plus par règle en 0.2.0 (index exact, descriptions pour
  l'empreinte, analyse) ; ce que chaque évaluation laisse dans les stores est
  identique dans les deux versions.
