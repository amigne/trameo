# ADR 0001 — Yjs comme format de référence du contenu

- **Statut** : accepté
- **Date** : 2026-11-28

## Contexte

Trameo doit fonctionner hors ligne, synchroniser plusieurs appareils et permettre plus tard la collaboration en temps réel (phase 2). Le stockage des pages doit aussi rendre possibles l'historique des versions, le voyage dans le temps et un miroir Markdown sur disque.

## Décision

Le contenu des pages et l'arborescence de chaque espace sont des documents **Yjs** (CRDT) :

- côté client : Yjs, `y-prosemirror` pour l'éditeur TipTap, `y-indexeddb` pour le cache hors ligne ;
- côté serveur : `pycrdt`, la liaison Python de `yrs`, qui lit et écrit le même format binaire que Yjs ;
- persistance : les mises à jour Yjs sont stockées en ajout seul dans PostgreSQL, et compactées régulièrement en instantanés.

Les données dérivées du contenu sont des **projections** recalculées à partir des documents Yjs. Elles ne font jamais autorité et peuvent être reconstruites : texte indexé, liens entre pages, Markdown miroir, vecteurs pour l'IA.

## Conséquences

- Les modifications faites hors ligne fusionnent sans conflit à résoudre. La collaboration en temps réel réutilise le même mécanisme.
- L'historique et le voyage dans le temps découlent directement du stockage en ajout seul.
- La recherche, les liens et l'export passent obligatoirement par un recalcul côté serveur, puisque le contenu est binaire.
- Le serveur doit contrôler les droits sur chaque mise à jour, car Yjs ne gère aucune notion de permission.
- Il faut compacter les documents pour limiter leur croissance.
- On dépend de la compatibilité entre `pycrdt` et Yjs. À valider dès la première tranche fonctionnelle.

## Alternatives écartées

- **Transformation opérationnelle (OT)** : elle exige un serveur central pour ordonner les opérations, ce qui ne convient pas au hors ligne ni à une synchro sans serveur.
- **Automerge** : un CRDT solide, mais moins bien intégré à ProseMirror, et sans implémentation Python aussi mûre.
- **Stockage JSON des blocs avec verrouillage ou « la dernière sauvegarde gagne »** : on perdrait des modifications faites hors ligne.
