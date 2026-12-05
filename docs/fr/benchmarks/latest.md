# Benchmark 0.1.0

*[English version](../../benchmarks/latest.md)*

Chiffres mesurés, pas estimés. Ils viennent de `scripts/benchmark.py`, lancé
depuis la racine du dépôt ; le script écrit `benchmark_results.json` avec son
environnement. Une autre machine donnera d'autres valeurs absolues : la forme
des courbes est portable, pas les microsecondes.

## Environnement et méthode

- CPython 3.13.18, 4 vCPU, Linux x86_64, machine
  partagée (environnement cloud). Sur cette machine, une même version mesurée
  plusieurs fois varie jusqu'à environ ±15 % sur 5 exécutions et ±6 % sur 15
  (contrôle A/A ci-dessous).
- Chaque valeur est la médiane de 15 exécutions complètes du
  script, alternées avec rc6 pour la comparaison de la dernière section.
- Arbre mesuré : `7f403dea0a1d…` (commit `11afa41`).
  Les changements suivants de 0.1.0 (documentation, version, changelog,
  licence, messages et docstrings traduits en anglais) ne changent pas la
  logique du code mesuré : arbre syntaxique identique, chaînes mises à part.

## Évaluation et rôle de l'index

| Règles | Une seule candidate (indexé) | Toutes candidates |
|---:|---:|---:|
| 1 | 10,1 µs | 10,3 µs |
| 10 | 10,5 µs | 28,5 µs |
| 50 | 11,0 µs | 106 µs |
| 100 | 11,6 µs | 202 µs |
| 500 | 17,0 µs | 987 µs |
| 1 000 | 24,0 µs | 2 067 µs |

Le coût dépend du nombre de règles candidates pour un fait, pas du nombre de
règles compilées. Ce qui reste à une seule candidate vient du parcours de
l'ordre d'enregistrement, gardé pour le départage déterministe.

## Actions (20 règles déclenchées)

| Retour de l'action | Médiane |
|---|---:|
| `None` | 47,4 µs |
| `Effect` | 83,1 µs |
| delta de contexte | 79,9 µs |

## Cascade de signaux dérivés

| Profondeur | Hops | Médiane |
|---:|---:|---:|
| 0 | 1 | 9,5 µs |
| 1 | 2 | 20,0 µs |
| 2 | 3 | 30,6 µs |
| 3 | 4 | 41,3 µs |
| 5 | 6 | 61,9 µs |
| 8 | 9 | 90,4 µs |
| 10 | 11 | 111 µs |

| Profondeur × branchement | Évaluations de règle | Médiane |
|---:|---:|---:|
| 3 × 2 | 15 | 146 µs |
| 4 × 2 | 31 | 305 µs |
| 5 × 2 | 63 | 636 µs |
| 4 × 3 | 121 | 1 192 µs |
| 6 × 2 | 127 | 1 272 µs |

La cascade linéaire coûte un hop de plus à chaque niveau ; le branchement
croît avec la taille du graphe de signaux, que l'application contrôle.

## Politique d'erreur (une règle qui lève)

| Politique | Médiane |
|---|---:|
| `continue` | 11,3 µs |
| `fail_fast` | 11,3 µs |
| `fail_loud` | 3,3 µs |

`fail_loud` interrompt l'évaluation à la première exception ; `continue` et
`fail_fast` tracent l'erreur et assemblent une `Decision` complète.

## `InMemoryFactStore.query()` (une entité)

| Faits stockés | Médiane |
|---:|---:|
| 1 000 | 60,5 µs |
| 5 000 | 309 µs |
| 10 000 | 660 µs |
| 50 000 | 3 726 µs |
| 100 000 | 7 639 µs |

Balayage linéaire, sans index par entité : le store mémoire sert aux tests,
démonstrations et prototypes, pas de base analytique (voir
[`production.md`](../production.md)).

## Compilation

| Règles | Médiane (création des règles et `compile()`) |
|---:|---:|
| 1 | 1,9 µs |
| 10 | 11,1 µs |
| 100 | 102 µs |
| 1 000 | 1 129 µs |
| 5 000 | 5 766 µs |

## Comparaison avec une boucle Python nue

| Règles | Boucle nue | Sinmonto | Rapport |
|---:|---:|---:|---:|
| 1 | 0,11 µs | 9,9 µs | ×89 |
| 10 | 0,28 µs | 28,0 µs | ×101 |
| 50 | 0,96 µs | 105 µs | ×165 |
| 100 | 3,0 µs | 203 µs | ×103 |
| 500 | 7,5 µs | 991 µs | ×213 |
| 1 000 | 18,8 µs | 2 065 µs | ×112 |

La boucle nue ne fait presque rien : ni trace, ni `Fact`, ni contexte, ni
validation. Le rapport mesure le prix de ces garanties, pas une comparaison
avec un autre moteur de règles.

## Mémoire

| Évaluations | Pic `tracemalloc` |
|---:|---:|
| 500 | 365 Kio |
| 1 000 | 662 Kio |
| 2 000 | 1 299 Kio |

La croissance vient des faits et du dernier contexte gardés par entité dans
les stores mémoire (rétention : voir [`production.md`](../production.md)).

## Non-régression par rapport à 0.1.0rc6

Chaque exécution de 0.1.0 est appariée à une exécution de rc6 du même tour ;
le critère porte sur la médiane des écarts appariés par scénario. Seuil :
+5 % au plus par scénario, aucun au-delà de +10 %, tout dépassement de +5 %
attribué à une garantie de 0.1.0 ; mémoire +5 % au plus. Un contrôle A/A
(rc6 contre rc6, mêmes tours) donne le bruit de la machine.

- 0.1.0 : 55 lignes sous le seuil, 0 à attribuer, 0 au-delà de +10 %.
- Contrôle A/A : 55 lignes sous le seuil ; écart médian maximal +6,1 %.

Plus fortes baisses : `handcoded_vs_sinmonto` rules=500 : -28,9 % ; `handcoded_vs_sinmonto` rules=1000 : -28,5 % ; `eval_all_candidates` rules=500 : -28,1 %.
