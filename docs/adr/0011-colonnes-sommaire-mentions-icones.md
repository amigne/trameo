# ADR 0011 — Colonnes, sommaire, mentions de personnes et icônes natives

- **Statut** : accepté
- **Date** : 2026-12-01

## Contexte

L'import d'espaces Notion réels a montré quatre éléments que Trameo ne savait pas représenter. Chacun était perdu ou aplati :

- les **colonnes**, mises l'une sous l'autre ;
- le **sommaire**, retiré ;
- les **mentions de personnes**, réduites à du texte « @Nom » ;
- les **icônes natives** de Notion (`currency-coin` en gris clair…), perdues : Trameo ne connaissait que l'émoji.

Ces quatre éléments sont aussi utiles sans import. Ils entrent donc dans le module de base, et le connecteur Notion les reprend.

## Décision

### Colonnes

| Bloc     | Nœud      | Contenu             | Attributs                                          | Markdown                                 |
| -------- | --------- | ------------------- | -------------------------------------------------- | ---------------------------------------- |
| Colonnes | `columns` | `column{2,10}`      | —                                                  | contenu des colonnes, l'un après l'autre |
| Colonne  | `column`  | `block+` (isolante) | `width` : part relative, 1 par défaut (non écrite) | son contenu                              |

- **Largeur en part relative** (`flex-grow`), et non en pourcentage. Ajouter ou retirer une colonne ne demande pas de recalculer les autres. Une valeur absente vaut 1.
- **Redimensionnement** : une poignée entre deux colonnes déplace la largeur de l'une vers l'autre, et n'écrit qu'à la fin du geste. Chaque colonne garde au moins 20 % de la largeur moyenne.
- **Barre « Colonnes »** (`contextToolbar`) :
  - ajouter une colonne à gauche ou à droite ;
  - remettre les largeurs égales ;
  - retirer les colonnes en gardant leur contenu ;
  - supprimer la colonne du curseur. Sous deux colonnes, le contenu restant sort des colonnes.
- **De 2 à 10 colonnes.** Le menu « / » en propose 2, 3 ou 4. Dix couvrent les mises en page réelles rencontrées, comme une semaine en sept colonnes.
- **Pas de colonnes dans des colonnes** : le menu « / » ne les propose pas, comme Notion.
- **Écran étroit** (≤ 640 px) : les colonnes s'empilent.
- **Markdown** : ce format n'a pas de colonnes, le contenu y est écrit dans l'ordre.

### Sommaire

- **Nœud `tableOfContents`** : un atome sans attribut. La liste des titres est recalculée à l'affichage comme à l'export, et n'est jamais enregistrée : elle ne peut pas se désynchroniser.
- Les titres sont lus de la même façon que pour les ancres (`headingsOf`, `headings_of`) : seul le texte compte, et l'ancre suit la règle de GitHub. Un clic amène au titre.
- **Markdown** : une liste de liens `- [Titre](#ancre)`, indentée à partir du niveau le plus haut.
- Pour cela, le contexte de conversion gagne `root` : le document en cours de conversion, côté client comme côté serveur. Le bloc n'a sinon que son propre nœud.

### Mentions de personnes

- **Nœud `mention`** dans le texte, avec trois attributs :
  - `userId` : le compte Trameo mentionné, ou rien ;
  - `label` : le nom au moment de l'insertion ;
  - `origin` : le système d'où vient une mention importée.
- **Saisie** : `@` cherche parmi les membres de l'espace. L'affichage suit le nom actuel du compte, et une personne qui a quitté l'espace est grisée. L'éditeur reçoit un `PeopleHost` (recherche, nom, abonnement), comme le `PageHost` des liens. L'application le nourrit avec l'API des membres, sous sa propre clé de cache.
- **Mention importée « à plat »** : une personne de Notion n'a pas de compte Trameo connu. La mention garde son nom et son origine, sans `userId`. Elle est mise en évidence (bordure pointillée, étiquette « Notion »), et une infobulle explique qu'elle n'est reliée à aucun membre. C'est le même nœud qu'une mention native : il pourra être relié plus tard, par exemple en rapprochant les adresses de courriel.
- **Markdown** et texte brut : `@Nom`.

### Icônes natives

- Une icône de page, de dossier ou d'encadré reste une chaîne. Elle vaut soit un émoji, soit `icon:<nom>` ou `icon:<nom>:<couleur>`. Elle tient toujours dans les 32 caractères de la colonne `icon`, et aucune migration n'est nécessaire.
- **Jeu d'icônes** : environ 180 icônes de Lucide (ISC), déjà utilisée par l'interface. La liste est tenue dans `NATIVE_ICONS` (`packages/editor/src/icons.tsx`). **Un nom n'est jamais renommé ni retiré**. Un nom inconnu (venu d'une version plus récente) s'affiche avec une icône neutre, et la valeur est gardée.
- **Couleurs** : les couleurs nommées de Trameo, plus `lightgray` comme Notion. Le gris par défaut n'est pas écrit.
- **Affichage** : un seul composant `IconGlyph`, utilisé par l'arbre, les listes, l'en-tête des pages et des dossiers, les liens de page et les encadrés.
- **Import Notion** : le nom Notion est rapproché d'une icône de Trameo, d'abord par une table, puis par les mots du nom (`user-circle` → `circle-user`, `currency-coin` → `coins`). Sans équivalent, l'icône devient un cercle de la même couleur, et son nom est signalé dans le rapport pour compléter la table.

### Marques incompatibles à l'écriture

La marque `code` de TipTap exclut toutes les autres. Un document qui combine du code et une couleur est refusé par ProseMirror, et la page passe en lecture seule. Les imports produisent pourtant ce cas : Notion colore souvent du code.

`write_fragment` rend donc les marques compatibles, pour toute écriture du serveur. Le code reste seul, sauf s'il porte un lien, qui est alors gardé à la place du code.

## Conséquences

- Un appareil resté sur une version antérieure affiche ces nouveaux blocs comme « non pris en charge ici », sans les perdre (ADR 0005). Il affiche une icône native comme du texte.
- Les blocs boutons de Notion ne sont pas repris : l'API ne donne pas leurs actions. Ils sont signalés dans le rapport, en attendant les automatisations ([amigne/trameo#9](https://github.com/amigne/trameo/issues/9)).
- Les mentions de date, les onglets et les blocs synchronisés restent aplatis à l'import : [amigne/trameo#6](https://github.com/amigne/trameo/issues/6), [amigne/trameo#7](https://github.com/amigne/trameo/issues/7) et [amigne/trameo#8](https://github.com/amigne/trameo/issues/8). Les dates et les onglets sont repris depuis l'[ADR 0013](0013-dates-et-onglets.md).

## Options écartées

- **Largeurs en pourcentages** : chaque ajout ou retrait de colonne réécrit toutes les autres, et deux personnes qui redimensionnent en même temps laissent une somme fausse.
- **Sommaire enregistré dans la page** : la liste se désynchronise des titres dès qu'un autre appareil les modifie.
- **Mention importée en texte simple** : l'origine se perd, et il devient impossible de la relier plus tard à un compte.
- **Reprendre les dessins des icônes de Notion** : ils appartiennent à Notion.
- **Charger toutes les icônes de Lucide** : plus de 1 500 icônes, soit plusieurs centaines de Ko de plus dans le premier chargement, pour un sélecteur qui n'existe pas encore.
