# Encodage canonique de Sinmonto, format 1

*[English version](../codec-format.md)*

Ce document spécifie, indépendamment du code Python, l'encodage textuel des
valeurs de l'univers de Sinmonto. `sinmonto.codec.encode()` et
`sinmonto.codec.decode()` le mettent en œuvre ; `sinmonto-sqlite` stocke ses
valeurs avec lui, `sinmonto-mcp` écrit son journal d'audit avec lui et
`sinmonto-cli` affiche avec lui. Un auditeur, ou un connecteur écrit dans un
autre langage, vérifie sa compatibilité à partir de ce document et des
vecteurs de test de [`codec-vectors.json`](../codec-vectors.json), sans lire
de Python.

## 1. Valeurs

L'univers est fermé. Feuilles : nul, booléens, entiers (au plus 2000 bits :
`-(2**2000) < n < 2**2000`), nombres flottants binaires (double IEEE 754,
dont `-0.0`, NaN et les infinis), nombres décimaux (`Decimal` de Python :
signe, coefficient, exposant, et les valeurs spéciales NaN, sNaN et les
infinis), texte (suite de points de code Unicode), octets, UUID, jours (dates
du calendrier, années 1 à 9999) et instants (date et heure avec un décalage
UTC fixe, à la microseconde). Conteneurs : mappings (ordonnés), listes,
tuples, ensembles et ensembles figés. Une clé de mapping ou un élément
d'ensemble est une valeur hachable (ni mapping, ni liste, ni ensemble, sauf
un ensemble figé) et n'est jamais NaN. Les conteneurs s'imbriquent sur 100
niveaux au plus.

## 2. Grammaire

L'encodage d'une valeur est un texte JSON (RFC 8259) :

| Valeur | Encodage |
|---|---|
| nul | `null` |
| booléen | `true`, `false` |
| entier | nombre JSON sans partie décimale ni exposant, `-` pour les négatifs, sans zéro en tête |
| flottant fini | nombre JSON, écrit comme décrit à la section 3 |
| flottant NaN, +infini, -infini | `{"t":"float","v":"nan"}`, `{"t":"float","v":"inf"}`, `{"t":"float","v":"-inf"}` |
| décimal | `{"t":"decimal","v":TEXTE}`, TEXTE comme décrit à la section 3 |
| texte | chaîne JSON |
| octets | `{"t":"bytes","v":BASE64}` |
| UUID | `{"t":"uuid","v":"xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"}`, hexadécimal en minuscules |
| jour | `{"t":"date","v":"AAAA-MM-JJ"}` |
| instant | `{"t":"datetime","v":"AAAA-MM-JJTHH:MM:SS.ffffff+HH:MM"}` |
| liste | tableau JSON des encodages de ses éléments, dans l'ordre |
| tuple | `{"t":"tuple","v":[...]}`, éléments dans l'ordre |
| mapping | `{"t":"dict","v":[[CLÉ,VALEUR],...]}`, paires dans l'ordre du mapping |
| ensemble | `{"t":"set","v":[...]}`, éléments triés comme décrit à la section 3 |
| ensemble figé | `{"t":"frozenset","v":[...]}`, éléments triés comme décrit à la section 3 |

Un objet JSON est toujours un objet étiqueté : exactement les deux membres
`"t"` puis `"v"`. Les objets JSON ne servent à rien d'autre.

## 3. Règles d'écriture

L'encodage est canonique : chaque valeur a exactement un encodage.

- **Forme du texte** : ASCII seulement. Aucun espace nulle part : les
  séparateurs sont `,` et `:` sans espace.
- **Chaînes** : les caractères `"` et `\` s'écrivent `\"` et `\\` ; les
  caractères de contrôle U+0008, U+0009, U+000A, U+000C et U+000D s'écrivent
  `\b`, `\t`, `\n`, `\f`, `\r` ; tout autre caractère sous U+0020 et tout
  caractère au-dessus de U+007E s'écrit `\uxxxx` avec quatre chiffres
  hexadécimaux en minuscules (un caractère au-dessus de U+FFFF sous la forme
  de sa paire de substitution UTF-16). Tout autre caractère ASCII, `/`
  compris, s'écrit tel quel.
- **Flottants finis** : la plus courte suite de chiffres décimaux qui se
  relit exactement comme le même double (aller-retour), au format du `repr`
  de Python : notation positionnelle avec au moins un chiffre après le point
  (`2.0`, `0.1`, `-0.0`) quand l'exposant décimal du nombre est au moins -4
  et inférieur à 16 ; sinon notation scientifique, mantisse sans `.0` final,
  `e`, un signe et au moins deux chiffres d'exposant (`1e+16`, `1e-05`,
  `1.5e+300`).
- **Décimaux** : la conversion « to-scientific-string » de la spécification
  General Decimal Arithmetic, lettre d'exposant en majuscule (`str(Decimal)`
  en Python sous le contexte decimal par défaut) : coefficient, signe
  et exposant exacts conservés (`1.20`, `-0`, `1E+400`, `0E-7`) ; valeurs
  spéciales `NaN`, `-NaN`, `sNaN`, `Infinity`, `-Infinity`, avec les
  éventuels chiffres de diagnostic d'un NaN (`NaN123`).
- **Octets** : Base64 standard (RFC 4648, section 4), avec remplissage, sans
  retour à la ligne.
- **Jours** : année sur quatre chiffres, mois et jour sur deux.
- **Instants** : date et heure locales au décalage UTC de la valeur,
  toujours avec six chiffres de microsecondes, suivies du décalage `+HH:MM`
  ou `-HH:MM`, prolongé de `:SS` puis de `.ffffff` seulement quand le
  décalage a des secondes ou des microsecondes ; UTC s'écrit `+00:00`,
  jamais `Z`.
- **Ensembles et ensembles figés** : éléments triés selon leur propre
  encodage, comparé comme une chaîne de caractères ASCII (ordre des octets).
- **Mappings** : paires dans l'ordre d'insertion du mapping.

## 4. Règles de lecture

`decode` lit un texte JSON et reconstruit la valeur : mappings en `dict`,
listes en `list`, tuples en `tuple`, ensembles en `set` et ensembles figés
en `frozenset`. Il refuse (`CodecError`, sous-classe de `ValueError`) :

- un texte qui n'est pas du JSON, ou qui utilise les constantes `NaN`,
  `Infinity` ou `-Infinity` ;
- un objet JSON qui n'est pas un objet étiqueté, une étiquette inconnue, ou
  une étiquette dont le `"v"` n'a pas la forme attendue ;
- un entier de plus de 2000 bits, ou plus de 100 niveaux de conteneurs ;
- un NaN comme élément d'ensemble ou clé de mapping, ou une clé de mapping
  non hachable ;
- tout texte qu'`encode` n'écrirait pas à l'identique : après décodage, la
  valeur est encodée de nouveau et le résultat doit être le texte reçu.
  Cette seule règle refuse les espaces, une autre écriture d'un nombre, un
  ensemble non trié, un élément d'ensemble ou une clé de mapping en double,
  l'hexadécimal en majuscules, une datetime écrite avec `Z` ou sans
  microsecondes, et toute autre forme non canonique.

La lecture n'exécute jamais de code : elle analyse du JSON et appelle les
constructeurs des types connus.

## 5. Propriétés

- **Fidélité** : pour toute valeur `v` de l'univers, `decode(encode(v))` est
  égal à `v` au sens exact : mêmes types, même forme exacte d'un décimal
  (`Decimal("1.20")` reste `1.20`), même signe d'un zéro, même NaN, même
  décalage UTC d'un instant, même ordre des clés d'un mapping. Un ensemble
  revient en `set` et un ensemble figé en `frozenset`, quel que soit leur
  contenu.
- **Unicité** : deux valeurs égales en ce sens exact ont le même encodage ;
  `decode` accepte exactement les textes qu'`encode` écrit.
- **Déterminisme** : l'encodage ne dépend ni de `PYTHONHASHSEED`, ni de la
  plateforme, ni du contexte décimal du thread.

Deux valeurs que le moteur tient pour égales ne sont pas toujours égales au
sens exact : `1`, `1.0` et `Decimal("1.00")` sont égales pour le moteur et
ont trois encodages ; `12:00+01:00` et `11:00+00:00` désignent le même
instant et ont deux encodages.

## 6. Versions

Ce document spécifie le format 1 (`sinmonto.codec.FORMAT_VERSION`). Le
format 1 prolonge le format de `sinmonto-sqlite` 0.1 avec les étiquettes
`date` et `datetime` : un texte écrit par `sinmonto-sqlite` 0.1 se relit
sans changement. Une modification des règles d'écriture ou de lecture
définirait un nouveau numéro de format.

## 7. Vecteurs de test

[`codec-vectors.json`](../codec-vectors.json) donne, sous `"valid"`, des
valeurs (en expressions Python) avec leur encodage exact, qui couvrent chaque
étiquette et les cas limites (`-0.0`, NaN, sNaN, `Decimal("1.20")`, entiers à
la borne, décalages UTC avec secondes, clés non textuelles, ordre d'un
ensemble) ; et sous `"invalid"`, des textes qu'`decode` doit refuser. Les
tests du cœur vérifient les deux listes dans les deux sens
(`tests/test_codec_vectors.py`).
