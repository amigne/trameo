# ADR 0007 — Dossiers, tags et modèle des bases de données

- **Statut** : accepté (dossiers et tags : réalisés ; bases de données : table réalisée, voir [ADR 0016](0016-databases.md) ; le reste en phase 2)
- **Date** : 2026-11-30

## Contexte

Les pages s'imbriquent déjà en sous-pages, comme dans Notion et AFFiNE. Il faut aussi :

1. des **dossiers**, pour ranger sans écrire de contenu ;
2. des **tags** propres à chaque espace, attribuables aux pages ;
3. un modèle pour les **bases de données à la Notion** (phase 2). Les bases touchent au même endroit que les dossiers et les tags (l'arbre et ce qu'on attache à une page) : on fixe leur modèle maintenant, pour que les dossiers et les tags n'aient pas à être repris.

Toutes ces données doivent fonctionner hors ligne et se fusionner sans conflit, comme le reste du document racine.

## Décision

### Dossiers : un type d'élément de l'arbre

Chaque entrée de `pages` (document racine) reçoit un champ `kind` : `page` ou `folder`. Une entrée sans ce champ (schéma 1) est une page : rien n'est à migrer. Le schéma passe en version 2.

- Un dossier a un titre, une icône, une place dans l'arbre et une corbeille, comme une page, mais pas de document de contenu.
- Les sous-pages restent possibles. Pages et dossiers s'imbriquent librement : un CRDT ne peut pas garantir de contrainte d'imbrication face à deux déplacements simultanés, et la souplesse convient à l'usage.
- Ouvrir un dossier montre son contenu en liste (titre, type, tags, date de création).

**Types inconnus.** Un `kind` qu'une version ne connaît pas (`database`, plus tard d'autres) est conservé intact. L'élément apparaît dans l'arbre comme « non pris en charge » ; on peut le déplacer, le renommer, le mettre à la corbeille, et ces opérations ne touchent que les champs communs. C'est ce qui permettra d'ajouter les bases sans casser les appareils restés sur une version antérieure.

### Tags : définis dans le document racine, une clé par tag sur la page

```
tags: Y.Map<tagId, Y.Map>   { name, color, createdAt }
pages[id]["tag:<tagId>"] = true
```

- **Une clé par tag**, et non une liste ou une sous-carte. Deux appareils qui taguent la même page hors ligne écrivent deux clés différentes : les deux ajouts survivent. Une liste dupliquerait, et une sous-carte créée à la volée par deux appareils ferait perdre l'une des deux.
- **Homonymes fusionnés à la lecture.** Deux appareils hors ligne peuvent créer chacun un tag « Lecture ». Client et serveur lisent alors un seul tag : celui au plus petit identifiant, auquel les pages de l'autre sont rattachées. La comparaison ignore la casse et les espaces superflus.
- **Suppression.** Supprimer un tag retire sa définition et ses clés sur toutes les pages, dans une transaction. Une clé qui arrive ensuite d'un appareil hors ligne désigne un tag absent : elle est ignorée.
- **Couleurs** : un nom parmi huit (`gray`, `red`, `orange`, `yellow`, `green`, `blue`, `purple`, `pink`). L'interface en dérive les teintes des deux thèmes.
- Tags simples, non hiérarchiques. Une hiérarchie (`projet/trameo`) pourra s'ajouter par convention de nom sans changer le format.
- Le serveur projette les tags dans `tags` et `page_tags` (recherche, export, API) : `GET /api/v1/workspaces/{id}/tags`.

### Bases de données (phase 2) : le modèle retenu

- **Une base est un élément de l'arbre** (`kind: "database"`). Ses lignes sont des pages enfants de la base, masquées une par une dans la barre latérale. Chaque ligne est une vraie page, avec son document de contenu.
- **Un document Yjs par base** contient :
  - le **schéma** : les propriétés, avec type, options, ordre et version ;
  - les **vues** : type (table, kanban, calendrier, galerie, liste), filtres, tris, regroupement, colonnes visibles et largeurs ;
  - les **valeurs**, ligne par ligne et cellule par cellule (`Y.Map<ligne, Y.Map<propriété, valeur>>`).
- **Pourquoi les valeurs dans la base et pas dans chaque page** :
  - une vue s'affiche en ouvrant un seul document, au lieu d'un par ligne ;
  - les filtres et les tris marchent hors ligne, sur l'appareil ;
  - deux personnes qui modifient deux cellules ne se gênent pas, car Yjs fusionne cellule par cellule.
- **Bloc « vue de base ».** Un bloc du registre affiche une vue d'une base au milieu d'une page (base « en ligne », vues liées).
- **Types de propriétés.** En phase 2 : texte, nombre, sélection, sélection multiple, date ou période, case à cocher, URL, e-mail, personne, créé le, modifié le, créé par. En phase 3 : relation, agrégation, formule. Changer le type d'une propriété passe par une conversion déclarée.
- **Tags de l'espace.** Une propriété de type « Tags de l'espace » lit et écrit les clés `tag:<id>` des pages : une seule sorte de tags, que la page soit une ligne de base ou non.
- **Projection.** Le serveur projette les valeurs dans PostgreSQL pour la recherche, l'export CSV (et donc le miroir en fichiers ouverts) et l'API. Le client reste la source de vérité.
- **Droits.** Ceux de l'espace. Les droits par ligne viendront avec les restrictions par page (phase 3).

## Conséquences

- Un appareil resté au schéma 1 voit les dossiers comme des pages. Ouvrir un dossier sur un tel appareil lui créerait un document de contenu vide : c'est sans gravité, et la tolérance aux types inconnus évite ce cas pour les types à venir.
- La liste qu'affiche un dossier (`ItemList`) est la première vue en table ; la table des bases en reprendra la forme.
- Une très grosse base (des dizaines de milliers de lignes) ferait un gros document. On pourra le découper (par tranches de lignes) sans changer le modèle des lignes-pages.
- Le document racine porte maintenant les tags : il grossit avec leur nombre, ce qui reste faible (quelques centaines de tags au plus).

## Options écartées

- **Dossiers hors de l'arbre** (collections à part, comme les « Organize » d'AFFiNE). Deux arborescences à tenir à jour et à synchroniser, pour un usage que l'arbre couvre déjà.
- **Pages-feuilles seulement** (Obsidian, Joplin) : il aurait fallu convertir les sous-pages existantes, et Notion comme AFFiNE gardent ce mécanisme.
- **Tags en liste** (`tags: string[]`) : ajouts simultanés dupliqués ou perdus.
- **Tags par nom, sans identifiant** : renommer un tag obligerait à réécrire toutes les pages qui le portent, et un renommage concurrent d'un ajout le ferait réapparaître sous l'ancien nom.
- **Valeurs des propriétés dans le document de chaque ligne** : une table de cent lignes demanderait cent documents pour s'afficher, et les filtres ne marcheraient pas sans eux.
