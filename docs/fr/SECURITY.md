# Politique de sécurité

*[English version](../../SECURITY.md)*

## Versions prises en charge

| Version | Prise en charge |
|---|---|
| 0.2.x | Oui |
| 0.1.x | Non : passer à la 0.2 avec le [guide de migration](./migration-0.2.md) |
| Pré-versions publiées avant 0.1.0 | Non |

La 0.2.0 corrige les constats de l'audit mathématique de la 0.1.0, listés
dans le [changelog](./CHANGELOG.md). Certains changent ce qu'une règle
décide : ils sont donc corrigés dans la 0.2 seulement, pas dans une version
0.1.x.

## Signaler une faille

Signalez une faille en privé avec le signalement privé de vulnérabilités de
GitHub : dans l'onglet **Security** du dépôt, choisissez **Report a
vulnerability**, ou ouvrez
<https://github.com/RuleLabs/sinmonto/security/advisories/new>.

Ne signalez pas une faille dans une issue, une pull request ou une discussion
publique.

Un bon signalement indique la version concernée, le problème et son impact, le
plus petit code qui le reproduit, ainsi que la version de Python et le
système.

## Traitement

Le projet a un seul mainteneur. Les signalements sont traités au mieux, sans
délai de réponse garanti. Une faille confirmée est corrigée dans une version
`0.2.n` et décrite dans un avis de sécurité GitHub.

## Périmètre

Le périmètre est le paquet `sinmonto` publié.

Les conditions et les actions des règles sont du code de l'application : le
moteur les exécute dans le même processus, sans bac à sable. Évaluer des règles
venant d'une source non fiable est donc hors du périmètre de cette politique,
tout comme l'exécuteur qui applique les effets renvoyés, qui appartient à
l'application.
