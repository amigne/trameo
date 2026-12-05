# ADR 0005 — Modules de blocs installés à la compilation

- **Statut** : accepté
- **Date** : 2026-11-29

## Contexte

Trameo ne doit pas se limiter aux blocs prévus par le projet : un utilisateur doit pouvoir ajouter les siens (un capteur domotique, un diagramme, un suivi d'avancement…) sous forme de modules. Trois questions se posent :

1. Comment un module déclare-t-il un bloc, et est-ce la même chose pour les blocs de base ?
2. Comment l'installe-t-on : à la compilation, ou à chaud depuis l'interface ?
3. Que devient un bloc quand un appareil ou le serveur n'a pas le module qui l'a créé ?

La troisième question est la plus risquée. Par défaut, `y-prosemirror` **supprime du document partagé** tout nœud que le schéma de l'éditeur ne connaît pas. Un appareil sans le module effacerait donc, pour tout le monde, les blocs créés ailleurs.

## Décision

**Un seul contrat pour tous les blocs.** Un module (`TrameoModule`, dans `@trameo/editor`) apporte des blocs, des marques, leurs entrées dans le menu « / » et la barre de mise en forme, ainsi que leur conversion en Markdown et en texte brut. Les blocs de base (`@trameo/blocks-core`) sont un module comme un autre, sans privilège. Côté serveur, un `BlockModule` (`trameo.blocks`) déclare les conversions équivalentes en Python. Les cas partagés de `fixtures/blocks` vérifient que client et serveur produisent le même résultat.

**Installation à la compilation.** Un module est un paquet npm et un paquet Python :

- côté web, il est listé dans `apps/web/src/modules.ts` ;
- côté serveur, le paquet est installé (groupe `modules` de `server/pyproject.toml`) et découvert par son point d'entrée `trameo.blocks`.

On reconstruit ensuite les images. Le code d'un module est donc relu, compilé et vérifié comme le reste de l'application.

**Préservation des blocs inconnus.** Avant de créer l'éditeur, on analyse le fragment Yjs de la page. Pour chaque nœud ou marque inconnus, on déclare un type « opaque » du même nom, qui garde ses attributs et son contenu : il s'affiche comme « bloc non pris en charge ici » et n'est jamais réécrit. Si un tel bloc arrive pendant l'édition, l'éditeur passe en lecture seule puis est recréé avec le schéma complété (`enableContentCheck` empêche l'effacement entre-temps). Côté serveur, la conversion d'un bloc inconnu reprend le texte de ses enfants, ou laisse un commentaire `<!-- trameo:type {attributs} -->`.

**Textes affichés** ([ADR 0027](0027-internationalization.md)). Les titres, descriptions et mots-clés des entrées d'un module restent en anglais dans sa définition (marqués par `msg`) et sont traduits à l'affichage, dans l'espace de noms du module. Le module fournit ses traductions dans `TrameoModule.messages`, enregistrées à son chargement. Les commandes « / » restent en anglais dans toutes les langues.

## Conséquences

- Ajouter un module demande de reconstruire les images : rien ne s'installe depuis l'interface pour l'instant.
- Un module s'exécute avec les mêmes droits que Trameo (dans le navigateur comme sur le serveur). Il faut donc lui faire confiance comme à une dépendance.
- Le type d'un bloc est stocké dans les documents. Le renommer revient à créer un autre bloc. Les types des modules tiers sont préfixés par le nom du module (`progressBar`).
- Le champ `version` des blocs est prévu pour des migrations, qui ne sont pas encore implémentées.

## Options écartées

- **Installation à chaud** (import maps, modules chargés depuis le serveur). C'est plus confortable, mais cela demande un modèle de confiance (signature, bac à sable, permissions) et une compatibilité d'API stable entre versions. On y reviendra en phase 3 sur la base de ce même contrat.
- **Liste blanche de blocs connus côté serveur, rejet des autres.** Cela casserait le local-first : un appareil plus récent ne pourrait plus écrire de blocs que le serveur ne connaît pas encore.
