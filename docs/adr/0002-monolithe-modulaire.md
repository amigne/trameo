# ADR 0002 — Monolithe modulaire pour le serveur

- **Statut** : accepté
- **Date** : 2026-11-28

## Contexte

Trameo est auto-hébergé, souvent sur une seule machine, et développé par une petite équipe. L'architecture doit pourtant pouvoir évoluer sur trois phases (collaboration, IA, extensions), sans être réécrite.

## Décision

Le serveur est **un seul paquet Python** (`trameo`), déployé en deux processus à partir de la même image : `api` (REST et WebSocket) et `worker` (tâches de fond). Il est découpé en modules métier : `identity`, `workspaces`, `access`, `documents`, `sync`, `search`, `links`, `files`, `transfer`, `mirror`, `backup`, `plugins`, `jobs`.

Les règles suivantes sont vérifiées en CI par `import-linter` :

- `api` n'appelle que les services publics des modules ;
- un module ne lit jamais les tables d'un autre module : il passe par le service de ce module ou par un événement ;
- `core` et `db` ne dépendent d'aucun module métier.

Les modules communiquent de façon asynchrone par une table _outbox_ dans PostgreSQL, que le worker consomme.

## Conséquences

- On déploie, observe et sauvegarde une seule application.
- Les frontières entre modules sont imposées par la CI et non par le réseau. Un module pourra devenir un service séparé si un besoin réel l'exige.
- Il faut faire respecter ces règles : un contournement casse la CI.

## Alternatives écartées

- **Microservices dès le départ** : beaucoup de complexité d'exploitation pour une application auto-hébergée, sans bénéfice à cette échelle.
- **Monolithe sans frontières** : rapide au début, mais les modules finissent emmêlés. Les phases 2 et 3 deviendraient coûteuses.
