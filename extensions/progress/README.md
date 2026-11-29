# trameo-block-progress

Module d'exemple pour Trameo : un bloc « barre de progression » avec un libellé et une
valeur de 0 à 100. Il sert de modèle pour écrire ses propres blocs (voir `docs/modules.md`).

- `src/` : le bloc côté navigateur (nœud TipTap, vue React, entrée du menu « / »,
  conversion en Markdown). Paquet npm `trameo-block-progress`.
- `python/` : la conversion côté serveur (export Markdown, texte pour la recherche).
  Paquet Python `trameo-block-progress`, chargé par le point d'entrée `trameo.blocks`.

Les cas de `fixtures/blocks/progression.json` vérifient que les deux côtés produisent le
même Markdown.
