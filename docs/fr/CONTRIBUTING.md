# Contribuer à sinmonto

*[English version](../../CONTRIBUTING.md)*

Merci de vous intéresser à `sinmonto` (*Sɛ́n mɔto*, fon pour « moteur de
règle »). Le projet est maintenu par son auteur et **n'accepte pas de
contribution de code** : les pull requests et correctifs venus de l'extérieur
ne sont pas fusionnés. Les signalements de bugs et les questions sont les
bienvenus sous forme d'issues GitHub.

## Avant de commencer

1. Lisez [`README.md`](README.md) pour l'installation et les limites connues.
2. Lisez [`docs/fr/core-spec.md`](./core-spec.md) pour le contrat observable du
   Core et la surface publique.
3. Pour les détails d'implémentation, lisez [`AGENTS.md`](../../AGENTS.md) et,
   selon le sujet, [`docs/fr/production.md`](./production.md).

## Invariants du Core

1. Pas de réseau Rete complet ; l'indexation alpha reste légère.
2. Le contexte est mutable pendant un cycle, puis gelé au commit ; ce n'est
   pas une structure de données persistante.
3. `Signal` et `Fact` sont deux types distincts.
4. Les règles décrivent des effets sous forme de données ; un exécuteur externe
   les applique.
5. Les conditions évaluées sont représentées dans la trace.
6. Le Core ne fournit pas de persistance sur plusieurs jours ; les stores par
   défaut sont en mémoire.
7. Le temps est injecté via `Clock`.
8. `engine.compile()` verrouille la configuration.
9. Les payloads utilisateur ne sont pas contraints par `__slots__`.
10. Le protocole `Evaluable` ne remplace pas les types métier distincts.

## Installer et tester

```bash
python -m pip install .
python3 tests/run_all.py
python3 examples/end_to_end.py
```

Le Core n'a aucune dépendance tierce à l'exécution. Les tests utilisent le
runner de la bibliothèque standard ; `pytest` n'est pas requis.

## Signaler un bug ou proposer un changement

Ouvrez une issue GitHub. Un bon rapport indique le comportement attendu, le
comportement observé, un reproducer minimal et la sortie des tests concernés.

- Une proposition qui change un comportement observable ou l'API doit nommer
  le contrat public touché.
- Les fonctionnalités hors du périmètre de la release sont décidées par le
  mainteneur.
- Dans les exemples, utilisez les noms publics exportés depuis `sinmonto`,
  pas les modules internes comme `sinmonto._core`.
- Ne signalez pas une faille de sécurité dans une issue publique : suivez
  [`SECURITY.md`](SECURITY.md).

## Licence

`sinmonto` est publié sous licence Apache 2.0 ; voir
[`LICENSE`](../../LICENSE).
