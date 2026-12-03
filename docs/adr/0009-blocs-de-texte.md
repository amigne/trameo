# ADR 0009 — Blocs de texte enrichis

- **Statut** : accepté
- **Date** : 2026-11-30

## Contexte

L'import (étape 8) ne doit rien perdre d'important. Notion, AFFiNE, Obsidian, Joplin et Confluence ont des tableaux, des liens entre pages, des blocs repliables, des maths, des titres jusqu'au niveau 6, des couleurs, des notes de bas de page, des encadrés plus riches que les nôtres, des tâches avec un statut et une échéance, et du code coloré. Il faut ces blocs avant d'écrire les importeurs (8c).

Le type et les attributs d'un bloc sont enregistrés dans chaque page (ADR 0005). Les choix ci-dessous fixent donc un format durable, compatible avec l'édition simultanée et le hors ligne.

## Décision

Tous ces blocs font partie du module de base, avec leur conversion en Markdown des deux côtés (cas partagés de `fixtures/blocks`).

### Principes communs

- **Rien de local n'est écrit dans le document.** Un bloc replié, un repliable ouvert ou fermé : cet état reste dans le navigateur. Sinon, un lecteur ne pourrait pas replier un bloc, et chaque clic ferait une modification partagée.
- **Couleurs par nom**, pas par valeur : `gray`, `brown`, `orange`, `yellow`, `green`, `blue`, `purple`, `pink`, `red`. Le thème clair et le thème sombre choisissent la teinte. Un nom inconnu est conservé et affiché sans couleur.
- **Lourd, donc chargé à la demande** : KaTeX et les grammaires de coloration du code ne sont téléchargés qu'à la première page qui en contient.
- **Markdown** : la syntaxe la plus répandue (GitHub, puis Obsidian), et du HTML simple là où le Markdown n'a rien (`<mark>`, `<sup>`, `<details>`), comme `<u>` pour le souligné.

### Blocs et marques

| Élément             | Type                                            | Attributs                                        | Markdown                           |
| ------------------- | ----------------------------------------------- | ------------------------------------------------ | ---------------------------------- |
| Titres 4 à 6        | `heading`                                       | `level` 1 à 6                                    | `####` à `######`                  |
| Tableau             | `table`, `tableRow`, `tableHeader`, `tableCell` | `colspan`, `rowspan`, `colwidth`, `background`   | tableau GitHub                     |
| Repliable           | `details`, `detailsSummary`, `detailsContent`   | —                                                | `<details><summary>`               |
| Maths en bloc       | `mathBlock`                                     | `latex`                                          | `$$ … $$`                          |
| Maths dans le texte | `mathInline`                                    | `latex`                                          | `$…$`                              |
| Note de bas de page | `footnote` (dans le texte)                      | `note`                                           | `[^1]`, définitions en fin de page |
| Lien vers une page  | `pageLink` (dans le texte)                      | `pageId`, `anchor`, `label`, `title`             | `[titre](/p/<id>#ancre)`           |
| Surlignage          | marque `highlight`                              | `color` (défaut `yellow`)                        | `<mark>…</mark>`                   |
| Couleur du texte    | marque `textColor`                              | `color`                                          | non exportée (texte seul)          |
| Exposant, indice    | marques `superscript`, `subscript`              | —                                                | `<sup>`, `<sub>`                   |
| Alignement          | attribut `textAlign` des paragraphes et titres  | `center`, `right`, `justify` (absent : à gauche) | non exporté (texte seul)           |

- **Tableau** : les cellules contiennent des blocs, comme dans Notion et Confluence. Le Markdown n'accepte qu'une ligne par cellule : les blocs d'une cellule y sont joints par `<br>`, et une cellule fusionnée laisse des cellules vides pour garder le nombre de colonnes. Sans ligne d'en-tête, l'export en ajoute une vide, comme l'exige GitHub.
- **Note de bas de page** : un nœud dans le texte qui porte sa note en texte simple, numérotée à l'affichage dans l'ordre de la page. Une liste séparée en fin de page (comme Obsidian) obligerait à garder deux endroits d'accord pendant l'édition simultanée ; un seul nœud ne peut pas se désynchroniser. Pour l'export, le contexte de conversion gagne `footnote(texte)`, qui renvoie `[^n]` et ajoute la définition en fin de document.
- **Lien vers une page** : `pageId` est la référence ; `title` garde le titre au moment de l'insertion, pour l'export et pour un appareil qui ne connaît pas la page ; `label` est un libellé choisi (alias d'Obsidian). L'affichage suit le titre actuel. L'éditeur reçoit un `PageHost` (recherche, titre, ouverture), comme le `FileHost` des fichiers : il ne connaît ni l'arbre ni le routage.
- **Ancres** : `anchor` vise un titre de la page cible par son texte réduit (`installer-trameo`), comme GitHub et Obsidian. Le lien survit à l'export Markdown. Renommer le titre casse l'ancre : le lien ouvre alors le haut de la page. Viser n'importe quel bloc demanderait un identifiant sur chaque bloc ; ce sera à faire avec les blocs de référence d'Obsidian (`^id`), dans l'importeur.

### Blocs existants enrichis

- **Encadré** (`callout`, version 2) :
  - six tons de plus : `important`, `success`, `question`, `bug`, `example`, `quote` ;
  - `icon` : émoji choisi, sinon l'icône du ton ;
  - `title` : titre libre, sinon aucun ;
  - `fold` : `null` (non repliable), `open` ou `closed`, l'état de départ.
  - Markdown au format d'Obsidian, compatible avec les alertes de GitHub : `> [!WARNING]- Titre`.
- **Tâche** (`taskItem`, version 2) :
  - `status` : `null`, `doing` ou `cancelled`, ou le caractère d'origine d'un statut d'Obsidian inconnu ici ;
  - `due` : échéance `AAAA-MM-JJ` ;
  - `assignee` : nom de la personne, en texte. Les personnes de Confluence ne sont pas des comptes de Trameo ;
  - `checked` reste la référence pour « fait ».
  - Markdown : `- [/]`, `- [-]`, `📅 2026-12-01` (format du module Tasks d'Obsidian), `@Nom`.
- **Code** (`codeBlock`, version 2) :
  - coloration par lowlight (highlight.js), langages chargés à la demande ; Bash a une grammaire enrichie (commandes, options, opérateurs et redirections, chemins, affectations, adresses, [#21](https://github.com/amigne/trameo/issues/21)) ;
  - police JetBrains Mono, fournie par l'application, pour tout le code (bloc et en ligne) ;
  - `lineNumbers` : numéros de ligne, affichés hors du texte (donc jamais copiés), sur une colonne plus foncée ; activés pour les blocs créés dans l'éditeur, l'attribut gardant `false` par défaut pour les blocs importés ou plus anciens ; avec les numéros, les lignes défilent au lieu de passer à la ligne ;
  - `title` : titre du bloc, comme dans Confluence, dans un onglet au-dessus du bloc à gauche ; l'onglet reste affiché quand le titre existe (le bloc lui fait alors de la place) ;
  - réglages (langage, numéros, « Copier ») dans un onglet au-dessus du bloc à droite, affiché tant que la souris est sur le bloc ou un onglet, ou que le curseur y est.
  - Markdown : ` ```python title="exemple.py" `.

### Contrat des modules

- `ToolbarItem.panel` : un bouton de la barre de mise en forme peut ouvrir un panneau (choix d'une couleur) au lieu d'agir tout de suite.
- `BlockDefinition.contextToolbar` : une barre d'outils qui s'affiche quand le curseur est dans le bloc (lignes et colonnes d'un tableau). Un module tiers en dispose de la même façon.
- `MarkdownContext.footnote(texte)` et `MarkdownContext.pageTitle(id)` (`page_title` en Python). Le serveur donne le titre actuel des pages du même espace lors de l'export ; le client peut faire de même avec l'arbre (`registry.toMarkdown(doc, { pageTitle })`).

## Conséquences

- Le schéma grandit : un appareil resté sur une ancienne version affiche les nouveaux blocs comme « non pris en charge ici », sans les perdre (ADR 0005).
- La couleur du texte et l'icône libre d'un encadré ne survivent pas à l'export Markdown, qui n'a rien pour elles.
- Les liens entre pages permettront les rétroliens : le serveur pourra relever les `pageId` comme il relève les `fileId`.

## Options écartées

- **Couleurs en valeurs CSS** (`#e03e3e`) : illisibles dans l'autre thème, et impossibles à faire évoluer.
- **Extension `Mathematics` de TipTap** : elle importe KaTeX d'emblée (≈ 250 Ko de plus dans le premier chargement).
- **Shiki pour la coloration** : plus fidèle, mais nettement plus lourd et asynchrone à chaque rendu ; lowlight suffit à un éditeur.
- **Identifiant sur chaque bloc** (`UniqueID`) : utile pour viser un paragraphe, mais l'extension génère des doublons au copier-coller et réécrit les documents de tous les appareils à l'ouverture. À reconsidérer avec les blocs de référence.
