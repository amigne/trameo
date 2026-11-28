# ADR 0003 — PostgreSQL 19 comme unique dépendance d'infrastructure

- **Statut** : accepté
- **Date** : 2026-11-28

## Contexte

Le serveur a besoin de stocker des données relationnelles, d'une recherche plein texte, d'une file de tâches de fond et d'un canal d'événements entre processus. Chaque service ajouté (Redis, Elasticsearch, RabbitMQ…) doit être déployé, sauvegardé et mis à jour par les personnes qui hébergent Trameo.

## Décision

En V1, **PostgreSQL 19** couvre tous ces besoins :

| Besoin                                  | Moyen dans PostgreSQL                                       |
| --------------------------------------- | ----------------------------------------------------------- |
| Données                                 | Tables relationnelles, migrations Alembic                   |
| Recherche plein texte                   | `tsvector` (configuration `french` + `unaccent`), `pg_trgm` |
| File de tâches, tâches planifiées       | `procrastinate` (`SELECT … FOR UPDATE SKIP LOCKED`)         |
| Événements entre modules                | Table _outbox_ et `LISTEN/NOTIFY`                           |
| Diffusion de la synchro entre instances | `LISTEN/NOTIFY` par document                                |
| Recherche sémantique (phase 3)          | `pgvector`                                                  |

Le fichier `docker-compose.yml` contient toutes les dépendances. Si un service supplémentaire s'impose plus tard, il y sera ajouté, au besoin dans un profil Compose facultatif.

## Conséquences

- Une seule base à sauvegarder et à restaurer, et la sauvegarde testée automatiquement porte sur l'ensemble des données.
- Les événements et les tâches sont transactionnels avec les données, sans perte possible entre deux systèmes.
- `LISTEN/NOTIFY` et la file dans Postgres ont des limites de débit. Elles suffisent largement pour un usage auto-hébergé. Il faudra mesurer avant la collaboration à grande échelle.

## Alternatives écartées

- **Redis** pour la file et la diffusion : un service de plus à exploiter, et une cohérence non transactionnelle avec les données. On le reconsidérera si `LISTEN/NOTIFY` devient un goulot d'étranglement.
- **Elasticsearch ou Meilisearch** : une recherche plus riche, mais lourde à héberger. La recherche dans Postgres suffit pour la phase 1.
