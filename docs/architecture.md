# Architecture de Trameo

Trameo est une application de notes et de connaissances **local-first** et auto-hébergée, sous licence BSD 3-Clause ([ADR 0004](adr/0004-licence-bsd-3-clause.md)). Elle est construite comme un **monolithe modulaire** : un serveur Python, une application web TypeScript utilisée hors ligne et une base PostgreSQL. Ces choix permettent de livrer la phase 1 simplement, sans fermer la porte aux phases 2 et 3 (collaboration, clients natifs, IA, extensions).

| Couche           | Choix                                                                                               |
| ---------------- | --------------------------------------------------------------------------------------------------- |
| Frontend         | TypeScript 7, React 19, Vite, TipTap/ProseMirror                                                    |
| Synchro          | CRDT Yjs côté client, `pycrdt` côté serveur (format binaire compatible)                             |
| Backend          | Python 3.15, FastAPI, SQLAlchemy 2 (async) + asyncpg, Alembic                                       |
| Outillage Python | `uv` pour installer Python 3.15, l'environnement virtuel et les paquets (`uv.lock`)                 |
| Base             | PostgreSQL 19 + pgvector (données, recherche plein texte et sémantique, file de tâches)             |
| Fichiers         | Rangés par empreinte SHA-256 derrière une interface : disque local en V1, S3 compatible plus tard   |
| Déploiement      | `docker-compose.yml` à la racine : `caddy`, `api`, `worker`, `postgres`, `gotenberg` (profil `pdf`) |

Les décisions structurantes sont détaillées dans des ADR (liste complète dans [docs/adr/](adr/)), notamment : [0001 Yjs comme format de référence](adr/0001-yjs-format-de-reference.md), [0002 Monolithe modulaire](adr/0002-monolithe-modulaire.md), [0003 PostgreSQL sans Redis](adr/0003-postgresql-sans-redis.md), [0004 Licence BSD 3-Clause](adr/0004-licence-bsd-3-clause.md), [0005 Modules de blocs](adr/0005-modules-de-blocs.md), [0006 Comptes et droits](adr/0006-comptes-et-droits.md), [0007 Dossiers, tags et bases de données](adr/0007-dossiers-tags-et-bases.md), [0008 Fichiers joints](adr/0008-fichiers-joints.md), [0009 Blocs de texte enrichis](adr/0009-blocs-de-texte.md), [0010 Import](adr/0010-import.md).

## 1. Principes directeurs

1. **Local-first.** Le client fonctionne sans réseau. Le serveur sert de point de synchro, d'autorité sur les droits et de stockage de référence ; ce n'est pas lui qui affiche les pages.
2. **Un seul format de vérité pour le contenu : le CRDT.** Le texte, les blocs et l'arborescence sont des documents Yjs. Tout le reste (texte indexé, liens, Markdown miroir) en est une _projection_, calculée côté serveur, et peut se reconstruire.
3. **Le monolithe modulaire avant les microservices.** Le serveur est un seul paquet Python découpé en modules aux frontières strictes, vérifiées par `import-linter`. Un module pourra devenir un service séparé s'il le faut, mais pas avant.
4. **PostgreSQL d'abord.** Données, recherche plein texte et sémantique, file de tâches : tout passe par Postgres tant que ça suffit. Aucun Redis ni Elasticsearch au démarrage, donc moins de pièces à sauvegarder et à faire tourner.
5. **Les blocs de base sont des extensions.** Paragraphe, titre, liste, code, image : chaque type de bloc est déclaré dans un registre, via l'API que les extensions tierces utiliseront plus tard. Cela garantit que l'API d'extension est réellement utilisable.
6. **Le modèle de droits est complet dès la V1.** Utilisateurs, groupes, espaces et droits par ressource sont dans le schéma dès le départ, même si l'interface V1 n'en expose qu'une partie.

## 2. Vue d'ensemble

```mermaid
flowchart LR
  subgraph Client["Client (navigateur, ou Tauri pour Windows et Android)"]
    UI["Interface React"]
    ED["Éditeur TipTap + registre de blocs"]
    YC["Docs Yjs"]
    IDB[("IndexedDB<br/>cache hors ligne")]
    UI --> ED --> YC
    YC <--> IDB
  end

  subgraph Serveur["Serveur Python 3.15"]
    API["API REST<br/>FastAPI"]
    SYNC["Passerelle de synchro<br/>WebSocket"]
    PROJ["Projections<br/>dans le processus api"]
    W["Worker<br/>tâches de fond"]
  end

  PG[("PostgreSQL 19<br/>+ pgvector")]
  FS[("Stockage fichiers<br/>disque local")]

  UI -- "HTTPS / JSON" --> API
  YC -- "WebSocket<br/>protocole Yjs" --> SYNC
  API --> PG
  SYNC --> PG
  SYNC --> PROJ
  PROJ --> PG
  API --> FS
  PG -- "file de tâches<br/>procrastinate" --> W
  W --> PG
  W --> FS
```

Trois processus tournent à partir de la même image Docker :

- `api` : l'API REST (comptes, espaces, arborescence, fichiers, recherche, IA, administration) et la passerelle WebSocket de synchro, servies par Uvicorn. Il calcule aussi les projections (section 3.5), écrit les instantanés Yjs et exécute les imports.
- `worker` : les tâches procrastinate (section 4.2) : indexation sémantique, exports d'espace, sauvegardes, ménage des fichiers, des espaces supprimés, des sessions et des archives d'export, rétention des conversations IA.
- `caddy` : il sert les fichiers statiques du frontend, s'occupe du TLS et transmet `/api` et `/sync` au processus `api`.

Le service facultatif `gotenberg` (profil Compose `pdf`) produit les PDF côté serveur (ADR 0038).

## 3. Modèle de contenu et synchronisation

### 3.1 Documents Yjs

| Document Yjs                | Contenu                                                                                                                                                                                                         | Granularité          |
| --------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------- |
| Document racine d'un espace | Arborescence des pages et dossiers (ordre fractionnaire), titres, icônes et couvertures (ADR 0015), bases de données (ADR 0016), tags, propriétés de page (ADR 0014, 0017), modèles (ADR 0017, 0026), corbeille | 1 par espace         |
| Document de page            | Blocs de la page (ProseMirror via `y-prosemirror`)                                                                                                                                                              | 1 par page           |
| Document de base de données | Colonnes (`properties`) et valeurs des lignes (`pages`), au format des propriétés (ADR 0016)                                                                                                                    | 1 par base           |
| Contenu synchronisé         | Blocs d'un bloc synchronisé, affiché à plusieurs endroits (ADR 0028)                                                                                                                                            | 1 par contenu        |
| Commentaires d'une page     | Fils et commentaires d'une page, ancrés au texte par des positions relatives Yjs (ADR 0031) ; id `comments-<page>`                                                                                              | 1 par page commentée |

Une page ne se charge que si on l'ouvre. On ne télécharge donc jamais l'espace entier, et le document racine reste petit.

**Identifiants.** Le document racine d'un espace s'appelle `space-<uuid de l'espace>`, et le document d'une page porte l'UUID de la page. Les UUID de page sont créés par le client, même hors ligne.

**Arborescence et tags dans le document racine** (`packages/workspace/src/schema.ts`, `server/src/trameo/documents/tree.py`, ADR 0007) :

```
pages: Y.Map<itemId, Y.Map>
  kind       string          page | folder | type à venir (absent = page)
  parent     string | null   élément parent (null = racine)
  order      string          clé d'ordre fractionnaire parmi les sœurs
  title      Y.Text          titre, fusionné caractère par caractère
  icon       string | null   émoji, ou icône native « icon:<nom>[:<couleur>] » (ADR 0011)
  cover      object          couverture { fileId, name, position } | { url, position } (ADR 0015)
  description string         texte court sous le titre (ADR 0024)
  locked     true            lecture seule jusqu'au déverrouillage (absent = déverrouillée, ADR 0024)
  aliases    [string]        autres noms de la page : recherche et liens `[[` (ADR 0024)
  listView   object          colonnes, tri et filtres d'un dossier (ADR 0025)
  journal    string          AAAA-MM-JJ : la page est le journal de ce jour (ADR 0025)
  journalHome true           le dossier qui reçoit les nouvelles pages du journal
  scratchpad string          AAAA-MM-JJ : note du scratchpad, rappelée à partir de ce jour (ADR 0053)
  template   true            un modèle (ADR 0017) ; sous une base, un modèle de ligne (ADR 0026)
  templateParent string      le modèle dont il hérite (ADR 0026)
  trashedAt  number | null   date de mise à la corbeille (ms)
  createdAt  number          date de création (ms)
  createdBy  string          compte qui l'a créé (ADR 0022)
  editedAt   number          dernière modification (ms ; absente = jamais depuis la création)
  editedBy   string          compte de cette modification
  tag:<id>   true            la page porte ce tag (une clé par tag)
tags: Y.Map<tagId, Y.Map>
  name       string          nom affiché
  color      string          gray, red, orange, yellow, green, blue, purple, pink
  createdAt  number          date de création (ms)
meta: Y.Map { schema: 2 }
```

- **Une carte à plat avec un pointeur `parent`**, et non des tableaux imbriqués. Avec des tableaux, déplacer une page revient à la supprimer puis la réinsérer, et deux déplacements simultanés la dupliquent. Ici, un déplacement modifie deux champs, et le dernier écrit l'emporte.
- **Ordre fractionnaire** (`fractional-indexing`). Une insertion ne modifie que la page insérée. Deux insertions simultanées au même endroit peuvent recevoir la même clé : on départage alors par identifiant.
- **Vers un autre espace** ([ADR 0052](adr/0052-move-pages-to-another-workspace.md)) : le serveur réécrit les pages (sous-pages, lignes, contenus synchronisés, fichiers joints) sous de nouveaux identifiants dans l'espace de destination, documents copiés tels quels puis identifiants réécrits en place ; un déplacement supprime ensuite les pages de la source et y réécrit les liens vers elles. Jamais hors ligne.
- **Cycles.** Deux déplacements croisés (A sous B pendant que B passe sous A) forment un cycle. Client et serveur le cassent de la même façon : la page du cycle au plus petit identifiant remonte à la racine. Une page dont la parente n'existe plus est rattachée à la racine.
- **Dossiers et types d'éléments.** Un dossier est un élément de l'arbre sans document de contenu ; pages et dossiers s'imbriquent librement, et les sous-pages restent possibles. Un `kind` inconnu de la version (écrit par une version plus récente) est conservé intact et s'affiche comme non pris en charge.
- **Tags.** Une clé `tag:<id>` par tag sur la page, pour que deux ajouts hors ligne survivent tous les deux. Deux tags homonymes créés hors ligne sont fusionnés à la lecture, de la même façon des deux côtés : le plus petit identifiant fait foi.
- **Corbeille.** Une page mise à la corbeille cache aussi ses sous-pages. La restaurer les ramène toutes ; si sa parente est elle-même à la corbeille, elle revient à la racine. La suppression définitive retire la branche de l'arbre.
- **Données venues des clients.** Les deux côtés ignorent les entrées mal formées.
- **Création d'un espace.** Un espace personnel (un par compte) reçoit un document racine et une page « Bienvenue » écrits avec pycrdt (`initial_workspace`), au format de `y-prosemirror`. Un espace partagé commence vide.

### 3.2 Protocole

- Le client ouvre **une seule connexion WebSocket** (`/sync`), sur laquelle il multiplexe plusieurs documents. Les messages sont ceux de `y-protocols` (étapes de synchro 1 et 2, mises à jour, _awareness_ pour la présence), préfixés par l'identifiant du document : trame binaire = `varString(docId)` + message y-protocols, avec l'encodage de lib0. L'implémentation est dans `server/src/trameo/sync/protocol.py` et `packages/sync/src/frames.ts`, et des tests vérifient que les deux côtés produisent les mêmes octets.
- S'abonner à un document, c'est envoyer l'étape 1 (son vecteur d'état). Le serveur répond par l'étape 2 (ce qui manque au client), puis par sa propre étape 1, à laquelle le client répond par ce qui manque au serveur. Les modifications faites hors ligne passent donc d'elles-mêmes à la reconnexion.
- La connexion porte la **génération de restauration** de l'instance (`/sync?generation=…`, [ADR 0019](adr/0019-restore-generation.md)). Une autre génération, ou aucune, est refusée avant toute trame (code 4410, génération actuelle en raison de fermeture) : un appareil dont la copie locale date d'avant une restauration ne la renvoie pas ; il compare ses documents à l'état restauré sans rien envoyer, propose d'exporter ce qui manque, efface sa copie et recharge.
- Toute trame invalide ferme la connexion avec le code 1002, une connexion non authentifiée avec 4401, un changement de droits ou de session avec 4409, et un client trop lent pour suivre avec 4008 (`server/src/trameo/api/sync.py`). Le client se reconnecte alors et se resynchronise. Un refus de droits sur un document ne ferme pas la connexion : le client reçoit un message `AUTH` pour ce document.
- Côté serveur, `pycrdt` applique et fusionne les mises à jour. Ce paquet est la liaison Python du moteur Rust `yrs`, qui reprend le format binaire de Yjs.
- Avant d'accepter une mise à jour, le serveur contrôle les **droits** : lecture pour s'abonner à un document, écriture pour le modifier.
- **Une seule instance** de `api` : les salles de synchro vivent en mémoire de ce processus. Une coordination entre plusieurs instances (par exemple `LISTEN/NOTIFY` sur le canal du document) n'est pas implémentée.

### 3.3 Persistance

```
doc_updates(id, doc_id, data bytea, created_at, author_id, touched) -- ajout seul (trigger)
doc_snapshots(id, doc_id, upto_update_id, state bytea, created_at) -- état compacté
```

- Toute mise à jour reçue est **ajoutée** à `doc_updates`, sans écraser l'existant. Un trigger PostgreSQL interdit toute modification d'une ligne. Chaque mise à jour garde son auteur (`author_id`) et les entrées qu'elle modifie (`touched`), pour l'historique (ADR 0035).
- Un **instantané** est écrit toutes les 200 mises à jour d'un document, par le hub de synchro du processus `api` (`SNAPSHOT_EVERY`, `trameo.sync.hub`). Le chargement part du dernier instantané, puis applique les mises à jour suivantes (`trameo.sync.store`).
- Les instantanés gardés selon une politique (horaire, puis quotidienne, puis hebdomadaire) servent directement à **l'historique des versions** (phase 2) et au **voyage dans le temps** (une idée pour se distinguer). Pour reconstruire l'état d'une page à une date T, il suffit de prendre le dernier instantané avant T et d'y appliquer les mises à jour suivantes jusqu'à T. L'historique des pages est en place ([ADR 0035](adr/0035-page-history.md)) : pour l'instant, toutes les mises à jour sont gardées, avec leur auteur.

### 3.4 Hors ligne

- `y-indexeddb` garde dans le navigateur chaque document ouvert ainsi que les mises à jour qui n'ont pas encore été envoyées.
- **Fichiers joints** (`apps/web/src/app/files.ts`, [ADR 0008](adr/0008-fichiers-joints.md)) : un fichier ajouté reçoit son identifiant sur l'appareil, le bloc est écrit tout de suite, et le fichier est gardé dans IndexedDB (`trameo:<compte>:fichiers`) jusqu'à son envoi. La file d'envoi reprend au retour du réseau et au rechargement ; l'envoi est rejouable côté serveur.
- Les autres opérations REST (créer un espace, par exemple) demandent encore le réseau.
- Il n'y a pas de conflit à résoudre pour le contenu, puisque le CRDT fusionne les modifications. Les conflits ne peuvent concerner que des opérations REST, et le serveur y répond par une erreur 409 explicite.

### 3.5 Projections

Quand un document change, le hub de synchro du processus `api` prévient des projecteurs en mémoire, qui recalculent les tables suivantes après un court délai (il n'y a pas de bus d'événements ni de table _outbox_) :

| Projection         | Table ou sortie                                                                          | Sert à                                                                    |
| ------------------ | ---------------------------------------------------------------------------------------- | ------------------------------------------------------------------------- |
| Arborescence       | `pages` (module `documents`) : type, parent effectif, titre, corbeille                   | Droits (remonter jusqu'à l'espace), recherche, tâches serveur             |
| Tags               | `tags`, `page_tags` (module `documents`)                                                 | Liste des tags, filtres, recherche, export                                |
| Fichiers cités     | `attachment_refs` (module `files`) : `fileId` relevés dans chaque page                   | Droit de lecture d'un fichier copié, ménage, export zip                   |
| Texte brut + titre | `page_search` (`tsvector`, configuration `trameo_fr` = `french` + `unaccent`, `pg_trgm`) | Recherche plein texte ([ADR 0021](adr/0021-search.md))                    |
| Liens entre pages  | `page_links`, `page_link_origins` (module `links`) : liens du contenu et des relations   | Pages liées, liens entrants ([ADR 0056](adr/0056-page-links.md))          |
| Markdown / CSV     | Volume `mirror/` — **pas encore implémenté**                                             | Miroir en fichiers ouverts                                                |
| Vecteurs           | `page_embeddings`, `page_embedding_sources` (pgvector), remplies par le `worker`         | Recherche sémantique, assistant ([ADR 0033](adr/0033-semantic-search.md)) |

Sont en place : l'arborescence et les tags (`TreeProjector`, 300 ms après la dernière modification du document racine, puis à chaque démarrage), les fichiers cités (`ReferenceProjector`, 2 secondes après la dernière modification d'une page), le texte de recherche (indexeur de `trameo.search`, qui rattrape au démarrage les pages jamais indexées), les liens entre pages (`LinkProjector` de `trameo.links`, 2 secondes après la dernière modification d'une page ou du document racine, qui rattrape au démarrage les documents jamais lus, ADR 0056) et l'index des commentaires (`CommentProjector`, ADR 0031). Ces cinq projections tournent dans le processus `api`. Les vecteurs sont calculés par le `worker` (tâche `trameo.semantic_index`, chaque minute) à partir du texte de `page_search`.

Aucune de ces tables ne fait autorité : elles se recalculent à partir des documents Yjs. Il n'existe pas encore de commande pour les reconstruire toutes à la demande.

## 4. Backend

### 4.1 Modules

```
server/src/trameo/
  core/          config, journalisation, erreurs, bus d'événements, injection de dépendances
  db/            moteur SQLAlchemy, sessions, migrations Alembic
  identity/      utilisateurs, sessions, mots de passe (Argon2id), invitations, jetons personnels ; groupes et OIDC plus tard
  workspaces/    espaces personnels et partagés
  access/        rôles, ACL par ressource, adhésions ; `allows(rôle, action)` est le seul test de droits
  documents/     métadonnées des pages, arborescence, corbeille
  blocks/        contenu des pages : lecture Yjs, Markdown, texte brut, modules de blocs
  sync/          passerelle WebSocket, persistance Yjs, compactage, instantanés
  search/        indexation et requêtes (plein texte, sens)
  links/         projection `page_links` et requêtes des pages liées (ADR 0056) ; la lecture des documents est dans documents/page_links.py
  comments/      commentaires (ADR 0031) : contrôle des mises à jour, projection, notifications
  files/         fichiers joints : envoi, stockage par empreinte, références, ménage (vignettes plus tard)
  transfer/      import d'archives (Obsidian, Notion, Joplin, AFFiNE, Markdown), de sauvegardes AFFiNE (affine_backup.py) et connexion à Notion (notion.py) vers un plan de pages ; écrit par api/importer.py
  backup/        sauvegarde, restauration testée automatiquement, alertes
  ai/            fournisseurs d'IA, clés chiffrées, réglages, conversations, consommation (ADR 0032)
  instance/      réglages de l'instance (export PDF, ADR 0038)
  pdf/           client du service de rendu PDF (Gotenberg)
  plugins/       registre des extensions côté serveur (prévu : paquet vide)
  jobs/          file de tâches dans Postgres (procrastinate), planification
  api/           routeurs FastAPI, schémas Pydantic, sécurité ; bootstrap.py assemble les modules
```

Les règles de dépendance sont vérifiées en CI :

- `api` n'accède qu'aux **services** publics des modules.
- Les modules métier sont indépendants les uns des autres et n'importent pas `api` (contrats `import-linter` de `server/pyproject.toml`). Les opérations qui en touchent plusieurs sont assemblées dans `trameo/api/bootstrap.py` ou dans `jobs/`.
- `core`, `db` et `blocks` ne dépendent d'aucun module métier. `blocks` n'a ni état ni table : tous les modules peuvent l'utiliser.

### 4.2 Événements et tâches

- **Pas de bus d'événements pour l'instant.** Les projections sont déclenchées en mémoire par le hub de synchro du processus `api` (section 3.5). Une table _outbox_ avec `NOTIFY` (ADR 0002, 0003) reste prévue pour les faire passer au worker sans perte d'événement ; elle n'existe pas encore.
- **La file de tâches est `procrastinate`** (`trameo/jobs/app.py`). Elle repose sur la base Postgres, gère les tâches périodiques et n'ajoute aucun service. L'API y dépose les tâches à la demande (sauvegarde manuelle, export d'un espace) ; le worker exécute aussi les tâches planifiées (ménages, indexation sémantique, sauvegarde quotidienne et son contrôle, rétention de l'IA).

### 4.3 Droits

```mermaid
erDiagram
  USER ||--o{ GROUP_MEMBER : "appartient"
  GROUP ||--o{ GROUP_MEMBER : "contient"
  WORKSPACE ||--o{ PAGE : "contient"
  PAGE ||--o{ PAGE : "parent de"
  ACL_ENTRY }o--|| WORKSPACE : "ou"
  ACL_ENTRY }o--|| PAGE : "ou"
  ACL_ENTRY }o--|| USER : "principal"
  ACL_ENTRY }o--|| GROUP : "principal"
  ACL_ENTRY {
    uuid resource_id
    text resource_type
    uuid principal_id
    text principal_type
    text role "owner | editor | commenter | viewer"
    bool inherit
  }
```

- **Rôles** : `owner`, `editor`, `commenter` et `viewer`, définis comme des ensembles d'actions (`read`, `comment`, `write`, `manage`) dans `trameo/access/policy.py`.
- **Résolution** : on part de la page, on remonte les parents jusqu'à l'espace et on garde la première ACL qui correspond, utilisateur direct ou groupe.
- **V1** : seuls les espaces portent des entrées, et seuls les utilisateurs en reçoivent. Chaque compte a un espace personnel, qu'il ne partage pas ; un espace partagé a ses membres. Les groupes (phase 2) et les restrictions par page (phase 3) ne demandent que de l'interface et des règles supplémentaires : aucune migration de schéma.
- **Synchro** : chaque document est autorisé séparément, en lecture à l'abonnement et en écriture à chaque mise à jour. Une page que le serveur ne sait pas encore rattacher à un espace (créée hors ligne) reste en attente au lieu d'être refusée. L'identifiant d'une page appartient pour toujours au premier espace qui l'a contenue (table `page_owners`) : après une suppression définitive, son contenu reste stocké, et aucun autre espace ne peut le réclamer en ajoutant cet identifiant à son arbre. Au démarrage, un contenu stocké sans espace connu est réservé à personne. Un refus ne ferme pas la connexion. Détails et raisons : [ADR 0006](adr/0006-comptes-et-droits.md).
- **Comptes** : le premier compte (administrateur) se crée avec un code écrit dans le journal du serveur ; les suivants, par lien d'invitation. `trameo reset-password <adresse>` réinitialise un mot de passe. Un administrateur peut aussi donner un mot de passe temporaire depuis l'application (#39) : valable 7 jours (`users.temporary_password_until`), il ne permet que de choisir un nouveau mot de passe (`password_change_required` sur toute autre route, synchronisation refusée) (#127).

### 4.4 Contrat d'API

- Les schémas Pydantic génèrent la spécification OpenAPI. `openapi-typescript` en tire les types et le client TypeScript (`packages/api-client`), régénérés à chaque build. Le contrat n'existe ainsi qu'à un seul endroit.
- L'API est versionnée sous `/api/v1`.
- Une erreur donne une phrase anglaise (`detail`), un code stable (`code`) et ses valeurs (`params`) ; le client traduit le code ([ADR 0027](adr/0027-internationalization.md)). Le texte que le serveur écrit pour une personne (en-têtes CSV, « Untitled », dossier d'import, alertes) passe par `tr()` dans la langue de la requête ou du compte.
- L'authentification web passe par un cookie de session `HttpOnly` et `SameSite=Lax`. Les requêtes de modification et les connexions WebSocket d'une autre origine sont refusées (`SameOriginMiddleware`), ce qui protège du CSRF. Les clients natifs et les scripts utilisent des jetons d'accès personnels (`Authorization: Bearer trm_…`, [ADR 0037](adr/0037-personal-access-tokens.md), [ADR 0041](adr/0041-native-clients.md)), exemptés du contrôle d'origine.

### 4.5 Environnement Python avec uv

`uv` est le seul outil utilisé pour Python, sur le poste de développement, en CI et dans l'image Docker. On n'utilise ni `pip`, ni `venv`, ni `pyenv`, ni Poetry.

| Besoin                | Commande ou fichier                                                                                                                                                                                                                                                                                   |
| --------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Version de Python     | `server/.python-version` contient `3.15` ; `uv python install` l'installe                                                                                                                                                                                                                             |
| Environnement virtuel | `server/.venv`, créé et mis à jour par `uv sync` (non versionné)                                                                                                                                                                                                                                      |
| Dépendances           | Déclarées dans `server/pyproject.toml`, ajoutées avec `uv add <paquet>` et `uv add --dev <paquet>`                                                                                                                                                                                                    |
| Verrouillage          | `server/uv.lock`, versionné ; la CI et l'image utilisent `uv sync --frozen`                                                                                                                                                                                                                           |
| Lancer une commande   | `uv run pytest`, `uv run alembic upgrade head`, `uv run trameo …`                                                                                                                                                                                                                                     |
| Image Docker          | Le binaire `uv` est copié depuis l'image officielle `ghcr.io/astral-sh/uv`. `uv python install` installe ensuite Python 3.15 et `uv sync --frozen --no-dev` installe les dépendances, à chaque fois dans une étape de build mise en cache. L'image finale ne contient que Python, `.venv` et le code. |

Test du 28/11/2026 sur le serveur de dev, avec **uv 0.13.10 et Python 3.15.2** : les paquets principaux s'installent tous sous forme de wheels précompilées et s'importent correctement. Il s'agit de FastAPI 0.165, Pydantic 2.14, SQLAlchemy 2.1, asyncpg 0.32, pycrdt 0.14, procrastinate 3.12, psycopg 3.3, argon2-cffi et Uvicorn.

**uv doit être tenu à jour** (`uv self update`). La liste des versions de Python qu'il sait télécharger est intégrée au binaire. Un uv ancien ne voit donc pas les nouvelles versions : la 0.12.3 ne proposait que la 3.15.0rc1. Pour la même raison, l'image Docker fixe explicitement la version d'uv (`ghcr.io/astral-sh/uv:0.13.15`), et on la met à jour en même temps que Python.

## 5. Frontend

### 5.1 Pile

| Besoin             | Choix                                                               | Pourquoi                                                             |
| ------------------ | ------------------------------------------------------------------- | -------------------------------------------------------------------- |
| Langage            | TypeScript 7 (`tsc` natif, 7.0.2) pour la vérification des types    | Vérification très rapide sur un monorepo                             |
| Build              | Vite 8 (Rolldown)                                                   | Indépendant du vérificateur de types                                 |
| UI                 | React 19                                                            | Écosystème TipTap, Radix, Tauri                                      |
| Éditeur            | TipTap 3 (ProseMirror) + `y-prosemirror`                            | Éditeur par blocs éprouvé, nœuds personnalisés, collaboration native |
| Composants         | Radix UI (primitives accessibles) + composants maison               | Accessibilité sans imposer de style                                  |
| Style              | Tailwind CSS 4 + jetons de design en variables CSS                  | Thèmes clair et sombre, cohérence                                    |
| Icônes             | Lucide                                                              | Trait fin et neutre, comme Notion et AFFiNE                          |
| Routage            | Routeur maison sur l'API History (`apps/web/src/app/navigation.ts`) | Peu de routes, aucune dépendance                                     |
| Données serveur    | TanStack Query sur le client généré                                 | Cache, invalidation, rejeu hors ligne                                |
| État local de l'UI | Petits magasins sur `useSyncExternalStore` et `localStorage`        | Simple, sans dépendance                                              |
| Tests              | Vitest (happy-dom) ; scripts Playwright (`scripts/e2e/`) en CI      | Tests unitaires et d'intégration, scénarios de bout en bout          |
| Clients natifs     | Tauri 2, qui réutilise `apps/web`                                   | Windows et Android faits (ADR 0041), iOS plus tard                   |

### 5.2 Registre de blocs (modules)

Les blocs viennent de **modules**. Un module exporte une définition (`packages/editor/src/contract.ts`) :

```ts
interface TrameoModule {
  id: string; // « core », « progress »…
  name: string;
  blocks?: BlockDefinition[];
  marks?: MarkDefinition[]; // gras, lien… avec leur bouton de barre d'outils
  extensions?: AnyExtension[]; // comportements sans nœud (raccourcis)
  messages?: Catalogs; // traductions de ses textes, par langue (ADR 0027)
}

interface BlockDefinition {
  type: string; // nom du nœud, stocké dans les documents
  version: number; // pour de futures migrations
  extensions: AnyExtension[]; // nœud TipTap, vue React, règles de saisie
  slash?: SlashItem[]; // entrées du menu « / »
  toMarkdown?(node: BlockNode, ctx: MarkdownContext): string;
  plainText?(node: BlockNode, ctx: MarkdownContext): string;
}
```

- **Les blocs de base sont un module comme un autre** (`packages/blocks-core`) : paragraphe, titres 1 à 6, listes à puces, numérotées et de tâches (statut, échéance, personne), citation, code coloré (langage, titre, numéros de ligne), séparateur, encadré (dix tons, émoji, titre, repliable), tableau, bloc repliable, formule en bloc et dans le texte (KaTeX), note de bas de page, lien vers une page (avec ancre), mention de personne, date (affichée au format de chaque lecteur), colonnes, onglets, sommaire, image, vidéo, son, PDF et fichier ; marques gras, italique, souligné, barré, surlignage, couleur du texte, exposant, indice, code et lien ([ADR 0009](adr/0009-blocs-de-texte.md), [ADR 0011](adr/0011-colonnes-sommaire-mentions-icones.md), [ADR 0013](adr/0013-dates-et-onglets.md)).
- **Blocs synchronisés** ([ADR 0028](adr/0028-synced-blocks.md)) : un contenu, document Yjs à part inscrit dans la carte `synced` du document racine, affiché par des nœuds `syncedBlock` ; le `SyncedHost` dessine un `PageEditor` de ce contenu dans le bloc. Même espace seulement ; la recherche et l'export le rendent à chaque emplacement.
- **Contenu du modèle des lignes** ([ADR 0051](adr/0051-row-template-content.md)) : une base nomme un de ses modèles de ligne (`contentTemplate`) ; le nœud `templateContent` d'une ligne ne stocke que sa place. Le client dessine le modèle rempli avec les valeurs de la ligne dans un `PageEditor` en lecture seule (`RowTemplateHost`) ; le serveur le rend avant chaque conversion (exports, PDF, recherche, assistant, API) avec le même moteur (`row-template.ts` / `row_template.py`, cas partagés).
- **Liens vers un bloc** ([ADR 0030](adr/0030-block-links.md)) : attribut global `blockId`, donné à la demande (« Copier le lien du bloc ») et unique dans la page ; `/p/<page>#<bloc>` cherche d'abord un bloc, puis un titre par son texte.
- **Liens entre pages** ([ADR 0009](adr/0009-blocs-de-texte.md)) : `[[` cherche une page de l'espace, `[[Page#titre` vise un de ses titres. L'application fournit au `PageEditor` un `PageHost` (recherche, titre actuel, titres d'une page, ouverture), comme le `FileHost` des fichiers. L'export Markdown donne aux liens le titre actuel des pages du même espace.
- **Fichiers joints dans les blocs** ([ADR 0008](adr/0008-fichiers-joints.md)) : un attribut `fileId` désigne un fichier joint, quel que soit le module. L'application fournit au `PageEditor` un `FileHost` (envoyer, adresse, état d'envoi), que les blocs lisent avec `useFile`. Coller ou déposer un fichier crée le bloc adapté à son type. Le module d'exemple `extensions/progress` montre un bloc tiers complet.
- **Langues** ([ADR 0027](adr/0027-internationalization.md)) : i18next, avec le texte anglais pour clé ; chaque paquet a ses catalogues `locales/<langue>.json` et son espace de noms, et la CI vérifie qu'ils couvrent le code. Les dates, heures et nombres passent par `FormatSettings` (langue, fuseau, cycle horaire, séparateurs choisis par chaque personne), le tri par `collator()`.
- **Le registre** (`BlockRegistry`) réunit les modules, refuse deux déclarations du même type, et fournit au `PageEditor` les extensions, les entrées du menu « / » et les boutons de la barre de mise en forme.
- **Installation depuis l'interface** : un administrateur de l'instance installe un paquet (zip : manifeste, client, roues), vérifié puis rangé sur le volume `/data/modules`. Au démarrage, le serveur et le worker en contrôlent la somme, ajoutent ses roues au `sys.path` et le découvrent par ses points d'entrée ; les appareils chargent son client, servi par Trameo sous `/api/v1/modules/files/`, avant de démarrer ([ADR 0050](adr/0050-module-installer.md)). Les blocs de base restent intégrés à l'image (`apps/web/src/modules.ts`, groupe `modules`), voir [`modules.md`](modules.md).
- **Conversions identiques des deux côtés.** La conversion en Markdown et en texte brut travaille sur le JSON ProseMirror. Le serveur la refait en Python (`trameo.blocks`) à partir du fragment Yjs, pour l'export (`GET /api/v1/pages/{id}/markdown`), puis la recherche et le miroir. Les cas de `fixtures/blocks/*.json` sont vérifiés par les deux côtés, et un test d'intégration fait relire par le serveur un contenu écrit par `y-prosemirror`.
- **Blocs d'un module absent.** `y-prosemirror` efface par défaut les nœuds que le schéma ne connaît pas. `packages/editor/src/preserve.ts` analyse donc le fragment avant de créer l'éditeur et déclare, pour chaque nœud ou marque inconnus, un type opaque du même nom qui les conserve intacts. Si un tel bloc arrive pendant l'édition, l'éditeur passe en lecture seule puis est recréé avec le schéma complété.
- **API et migrations des modules.** Un module n'importe que l'API versionnée (`@trameo/module-api`, `trameo_module_api`, [ADR 0048](adr/0048-module-api.md)). Un bloc garde la version de sa forme dans `blockVersion` : l'éditeur écrit les migrations à l'ouverture de la page, le serveur les applique sans écrire avant l'export, la recherche et le miroir, et un bloc plus récent que le module est conservé tel quel ([ADR 0049](adr/0049-block-migrations.md)).

### 5.3 Interface

La structure reprend les conventions de Notion, AFFiNE et Obsidian, avec une présentation sobre et dense, inspirée de Linear :

```
┌───────────────┬───────────────────────────────────────────────┬─────────────┐
│ ▾ Espace      │  Espace / Projet / Page            ⟲  ⋯  Part.│             │
│ ⌕ Rechercher  ├───────────────────────────────────────────────┤  Panneau    │
│ ⌂ Accueil     │                                               │  latéral    │
│               │     📄 Titre de la page                        │  (repliable)│
│ FAVORIS       │                                               │             │
│  • Page A     │     Texte, blocs, « / » pour insérer…          │  Sommaire   │
│ PAGES         │                                               │  Liens      │
│  ▸ Projet     │                                               │  entrants   │
│    • Page     │        (largeur de lecture ~720 px,           │  Historique │
│  ▸ Notes      │         option « pleine largeur »)            │             │
│               │                                               │             │
│ 🗑 Corbeille   │                                               │             │
│ ⚙ Réglages    │                                               │             │
└───────────────┴───────────────────────────────────────────────┴─────────────┘
```

- **Barre latérale gauche** (redimensionnable, repliable avec `Ctrl+\`) : sélecteur d'espace, recherche, accueil, favoris, arborescence de pages et de dossiers réorganisable par glisser-déposer, tags de l'espace, corbeille.
- **En-tête** : fil d'Ariane, état de synchro (en ligne, hors ligne, en cours), historique, partage, menu de page.
- **Tags** : pastilles sous le titre d'une page, sélecteur qui filtre et crée au clavier ; la vue d'un tag liste ses pages, et permet de le renommer, de changer sa couleur ou de le supprimer.
- **Dossier** : son contenu en liste (titre, type, tags, date). Cette liste est la première vue en table, que les bases de données reprendront.
- **Éditeur** : largeur de lecture confortable, poignée `⋮⋮` au survol pour déplacer un bloc, menu « / », barre de mise en forme flottante sur une sélection.
- **Panneau droit** (phase 2) : sommaire, liens entrants et sortants, commentaires, historique.
- **Palette de commandes** (`Ctrl+K`) pour la navigation et les actions. Tout se fait aussi au clavier.
- **Charte** : gris neutres, une seule couleur d'accent, police Inter pour l'interface et une police mono pour le code, espacement sur une grille de 4 px, thèmes clair et sombre par jetons CSS, animations courtes (150 ms au plus) et désactivées si l'utilisateur le demande (`prefers-reduced-motion`).
- **Accessibilité** : contraste WCAG AA, focus visible, navigation au clavier dans l'arborescence (rôle ARIA `tree`).

## 6. Organisation du dépôt

```
trameo/
  apps/
    web/                  application React (Vite)
    desktop/              application Tauri (Windows, Android, ADR 0041)
  packages/
    ui/                   jetons de design et composants
    editor/               intégration TipTap, registre de blocs
    blocks-core/          module des blocs de base (texte, listes, code, encadré, médias…)
    sync/                 fournisseur Yjs multiplexé, IndexedDB, état de connexion
    workspace/            arborescence (pages, dossiers) et tags sur le document racine
    api-client/           client et types générés depuis OpenAPI
    i18n/                 instance i18next, langues, formats de dates et de nombres
  extensions/
    progress/             module d'exemple : bloc « barre de progression » (web + python/)
  server/
    src/trameo/           paquet Python (modules de la section 4.1)
    tests/
    .python-version       3.15
    pyproject.toml        géré par uv
    uv.lock
    Dockerfile            image unique api/worker, construite avec uv
  fixtures/               cas partagés client/serveur (blocs, Markdown)
  docker-compose.yml      déploiement complet : caddy, api, worker, postgres, volumes
  docker-compose.dev.yml  surcharges de dev : ports de postgres et api sur 127.0.0.1, TRAMEO_ENV=dev
  .env.example            variables TRAMEO_* à copier en .env
  deploy/
    Caddyfile
    web.Dockerfile        compile le frontend et le place dans l'image Caddy
  scripts/                contrôles de la doc et des catalogues, scénarios e2e, captures, APK Android
  docs/
    architecture.md
    adr/                  décisions d'architecture numérotées
    users/                guide utilisateur (anglais, français), publié sur le wiki
  pnpm-workspace.yaml
  .github/workflows/      CI : lint, types, tests, import-linter, build des images
```

Outils :

- **TypeScript** : pnpm pour les espaces de travail, Biome pour le lint et le formatage, `tsc --build` (TypeScript 7) pour vérifier les types.
- **Python** : uv pour la version de Python, l'environnement et les paquets (section 4.5), Ruff pour le lint et le formatage, mypy en mode strict, pytest avec testcontainers pour lancer un vrai PostgreSQL 19 pendant les tests.

## 7. Exploitation

### 7.1 Déploiement en conteneurs

Le fichier `docker-compose.yml` à la racine décrit tout ce qu'il faut pour faire tourner Trameo, dépendances comprises. Il n'y a rien à installer à côté, à part Docker.

| Service     | Image                                                                           | Rôle                                                                  | Volumes                                           |
| ----------- | ------------------------------------------------------------------------------- | --------------------------------------------------------------------- | ------------------------------------------------- |
| `postgres`  | `pgvector/pgvector:0.8.7-pg19-trixie` (PostgreSQL 19 + pgvector)                | Base de données, recherche, file de tâches                            | `pgdata`                                          |
| `api`       | `trameo-server` (construite depuis `server/Dockerfile`)                         | API REST et synchro WebSocket ; lance les migrations au démarrage     | `files`                                           |
| `worker`    | `trameo-server` (même image, autre commande)                                    | Tâches de fond : indexation sémantique, exports, sauvegardes, ménages | `files`, `mirror` (réservé, inutilisé), `backups` |
| `caddy`     | `trameo-web` (construite depuis `deploy/web.Dockerfile`, sur la base `caddy:2`) | Frontend statique, TLS, proxy vers `api`                              | `caddy_data`, `caddy_config`                      |
| `gotenberg` | `gotenberg/gotenberg` (profil `pdf`, facultatif)                                | Rendu PDF côté serveur (ADR 0038)                                     | —                                                 |

- **Ordre de démarrage** : `api` et `worker` attendent que `postgres` soit prêt (`depends_on` avec `condition: service_healthy`, et `pg_isready` comme test de santé). `caddy` attend que `api` réponde sur `/readyz`.
- **Réseau** : seul `caddy` publie des ports (80 et 443). `postgres` reste sur le réseau interne.
- **Derrière un autre proxy** (Traefik, nginx, HAProxy…) : `TRAMEO_SITE_ADDRESS=:80`, le proxy termine le TLS et transmet tout à `caddy:80`. `TRAMEO_TRUSTED_PROXIES` doit alors donner l'adresse ou le réseau de ce proxy (adresses ou plages CIDR séparées par des espaces, ou `private_ranges`) : Caddy garde ses en-têtes `X-Forwarded-For` et `X-Forwarded-Proto`. Sans cela, l'API prend le proxy pour le client : tous les utilisateurs partagent la même limite de tentatives de connexion, et l'API croit la requête arrivée en HTTP simple (elle l'écrit une fois dans les journaux, au premier appel en `prod`). Côté API, Uvicorn ne croit ces en-têtes que venant de la boucle locale et du réseau auquel le conteneur est relié, où tourne Caddy (`TRAMEO_FORWARDED_ALLOW_IPS` vide, #294) ; un réseau public relié n'est jamais cru, et hors conteneur (`trameo serve` sur un hôte) seule la boucle locale l'est (#473). Si l'API est servie par un autre proxy, sans le Caddy du compose, `TRAMEO_FORWARDED_ALLOW_IPS` donne l'adresse ou le réseau de ce proxy, jamais une plage privée entière : tout client de cette plage pourrait choisir son adresse. Au démarrage en `prod`, le journal signale toute plage plus large qu'un /16 (/64 en IPv6).
- **Durée des sessions** : une session expire après 30 jours sans activité (`SESSION_IDLE`, prolongée à chaque visite) et, au plus tard, 90 jours après la connexion (`SESSION_LIFETIME`, #158), même utilisée chaque jour. Le cookie ne dure pas plus longtemps que cette durée absolue.
- **Cookie de session** : `HttpOnly`, `SameSite=Lax`, et toujours `Secure` en `prod`, quel que soit le schéma vu par l'API, pour qu'une erreur de configuration du proxy ne puisse pas l'envoyer en clair (#146). Hors `prod`, il n'est `Secure` que pour une requête arrivée en HTTPS. `TRAMEO_SECURE_COOKIES` force l'un ou l'autre ; `false` sert seulement à une instance `prod` servie volontairement en HTTP simple, sans TLS nulle part, où les navigateurs refuseraient un cookie `Secure`.
- **Vérifier un déploiement derrière un proxy** : après avoir rempli `TRAMEO_TRUSTED_PROXIES`, se connecter puis, dans les outils de développement du navigateur, contrôler que le cookie `trameo_session` porte `Secure` ; les journaux de `api` ne doivent pas contenir « Request received over plain HTTP in prod ».
- **Conteneur Caddy sans privilèges** : il tourne en root dans le conteneur, mais sans aucune capacité sauf l'ouverture des ports 80 et 443 (`cap_drop: [ALL]`, `no-new-privileges`) ; ses volumes restent utilisables tels quels (#210). `GET /api/v1/instance` ne donne la version exacte qu'aux comptes connectés.
- **En-têtes de sécurité** : Caddy les pose lui-même, quel que soit le proxy devant lui. L'application reçoit une CSP stricte (scripts du site seulement, pas de `eval`, aucun objet, pas d'intégration dans un autre site) ; toutes les réponses reçoivent `Strict-Transport-Security` (ignoré en HTTP simple), `nosniff`, `X-Frame-Options`, `Referrer-Policy`, `Cross-Origin-Opener-Policy` et `Permissions-Policy`. Les fichiers joints gardent leur propre CSP (`sandbox`). Les images ne viennent que de Trameo (`img-src 'self' data: blob:`) : une couverture donnée par adresse est relayée par le serveur (`GET /api/v1/covers/external`, #129), à travers la garde d'adresses (`trameo.core.network`, jamais le réseau du serveur), redirections suivies une à une, images matricielles de 10 Mio au plus. Le navigateur des lecteurs ne contacte donc jamais l'hôte de l'image, qui ne voit que le serveur.
- **Images publiées** (#153) : une étiquette `vX.Y.Z` posée sur un commit de `dev` lance `.github/workflows/release.yml`. Le workflow vérifie que l'étiquette correspond à la version du serveur (`pyproject.toml` et `trameo.__version__`), que le commit est sur `dev` et que sa CI a réussi. Il construit ensuite `trameo-server` (API et worker) et `trameo-web` (application servie par Caddy) pour `linux/amd64`, les publie sur `ghcr.io/<propriétaire>/`, étiquetées `X.Y.Z`, `X.Y` et `latest` (une préversion ne reçoit que la sienne), et crée la release GitHub. `docker-compose.yml` désigne ces images (`TRAMEO_IMAGES`, `TRAMEO_VERSION`) tout en gardant leur `build`, ce qui permet de les construire depuis les sources avec `--build`. Les actions de ce workflow sont épinglées par SHA, puisqu'il peut écrire des paquets.
- **Identification du build** (#151, #236) : la fenêtre « À propos » montre la version du serveur, le commit ou, pour une version publiée, la date de construction, et le journal des versions (`RELEASES`, `server/src/trameo/build_info.py`). `/api/v1/instance` ne les donne qu'aux comptes connectés : rien dans le bundle public ni dans une réponse anonyme n'indique la version exacte, et le schéma OpenAPI n'est pas servi en production (il est dans `packages/api-client/openapi.json`). L'image `trameo-server` est construite sans `.git` : elle reçoit `TRAMEO_BUILD_COMMIT` et `TRAMEO_BUILD_RELEASE` en arguments de build (`docker-compose.yml`) et les écrit avec la date dans le fichier `TRAMEO_BUILD_FILE`. Hors Docker, le serveur les demande à git ; est une version publiée un commit portant une étiquette `v*`.
- **Volumes nommés** : les données survivent aux mises à jour. Le volume `mirror` est réservé au futur miroir Markdown : rien n'y est écrit pour l'instant.
- **Redis et autres services** : la V1 n'en a pas besoin, car PostgreSQL fait office de file de tâches et de canal d'événements (section 4.2). Si un service s'ajoute plus tard (Redis pour du cache ou pour diffuser la synchro entre plusieurs instances, un moteur d'OCR, un serveur Ollama), il sera déclaré dans ce même fichier. Les services facultatifs seront rangés dans des _profils_ Compose, par exemple `docker compose --profile ai up`.
- **Développement** : `docker-compose.dev.yml` publie `postgres` et `api` sur 127.0.0.1 et passe l'API en `TRAMEO_ENV=dev` ; il ne monte pas le code source. Pour le rechargement à chaud, on lance `postgres` seul en conteneur, puis le serveur avec `uv run trameo serve --reload --migrate` et le frontend avec `pnpm dev`. `docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build` construit la pile complète depuis les sources.

### 7.2 Configuration et maintenance

- **Installation et mise à jour** : `cp .env.example .env`, puis `docker compose pull && docker compose up -d`. `TRAMEO_VERSION` fixe la version déployée ; pour mettre à jour, on la change et on relance ces deux commandes. La configuration, secrets compris (`POSTGRES_PASSWORD`, `TRAMEO_SECRETS_KEY`, `TRAMEO_SMTP_PASSWORD`), passe par des variables d'environnement lues dans `.env`. Au premier démarrage, le code de configuration du compte administrateur s'affiche dans `docker compose logs api`.
- **Migrations** : Alembic, lancé automatiquement au démarrage de `api`, avec un verrou consultatif Postgres pour qu'une seule instance migre à la fois. Avant la première mise en service, les révisions ont été réunies en une seule, `0001_initial` (2026-12-02 : d'abord 0001 à 0008, puis cette 0001 et 0002). Les révisions écrites entre deux versions sont de même réunies avant chaque publication ; une révision publiée ne l'est jamais. Depuis 0.3.5, une base à une révision inconnue (d'une préversion, ou d'une version plus récente) est refusée au démarrage, sans rien changer, avec la marche à suivre : la mettre à jour d'abord avec Trameo 0.3.0, qui reprenait encore les révisions réunies. Désormais, chaque changement de schéma est une nouvelle migration.
- **Fichiers joints** : volume `files` (`TRAMEO_FILES_DIR`). `TRAMEO_MAX_UPLOAD_MB` fixe la taille maximale d'un envoi (100 Mo), `TRAMEO_FILES_GRACE_DAYS` le délai avant de supprimer un fichier qu'aucune page ne contient plus (30 jours, ménage horaire du worker). Les autres requêtes ne dépassent pas 8 Mio : l'API refuse au-delà (413) avant de lire le corps, et le Caddy fourni applique la même limite (#539) ; les envois de fichiers, les imports d'archives et les paquets de modules gardent leurs propres limites.
- **Espaces supprimés** (#42) : la suppression par un propriétaire masque l'espace et suspend aussitôt ses entrées d'ACL ; un administrateur peut le restaurer pendant `TRAMEO_WORKSPACES_GRACE_DAYS` (30 jours). Le ménage horaire du worker efface ensuite ses documents Yjs, ses citations de fichiers, ses entrées d'ACL et sa ligne (pages, tags, fichiers et entrées de recherche suivent par cascade). Ses identifiants de pages restent réservés dans `page_owners`.
- **Sauvegarde qui se prouve** ([ADR 0012](adr/0012-sauvegarde.md), [guide](sauvegarde.md)) : `pg_dump` dans une image cohérente et copie des nouveaux fichiers joints (partagés entre sauvegardes), planifiés par le worker. Chaque sauvegarde est aussitôt restaurée dans une base jetable, puis contrôlée : schéma, comptages table par table, documents Yjs relus, fichiers présents et empreintes. En cas d'échec ou de retard, une alerte part par webhook ou courriel ; `trameo backup restore` remet l'instance en état. Les sauvegardes peuvent être chiffrées au repos, par une clé secrète ou une clé publique ([ADR 0047](adr/0047-backup-encryption.md)).
- **Observabilité** : journaux JSON structurés sur la sortie standard, `/healthz` et `/readyz`. Aucune métrique n'est exportée.

## 8. Ce que la V1 contient et ce qu'elle prépare

| Fonction de la phase 1                    | Où dans l'architecture                                                                                        |
| ----------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| Éditeur par blocs, glisser-déposer, « / » | `packages/editor`, `blocks-core`                                                                              |
| Pages imbriquées, corbeille               | Document racine Yjs + `documents/`                                                                            |
| Hors ligne et synchro                     | `packages/sync`, `sync/`, IndexedDB                                                                           |
| Serveur Docker, comptes, sauvegarde       | `deploy/`, `identity/`, `backup/`                                                                             |
| Plusieurs espaces par utilisateur         | `workspaces/`, `access/`                                                                                      |
| Import et export Markdown                 | `transfer/` (import, ADR 0010), `jobs/exports.py` (export d'un espace, ADR 0029) + `markdown` de chaque bloc  |
| Archive Trameo d'un espace                | `transfer/workspace_archive.py`, `jobs/trameo_export.py`, `api/trameo_import.py` (ADR 0034)                   |
| Présence et curseurs                      | `sync/hub.py` (état par page, compte imposé), `editor/src/presence.ts`, `web/src/app/presence.tsx` (ADR 0039) |
| Colonnes formule                          | `workspace/src/formula.ts`, `documents/formula.py`, cas communs `formula-cases.json` (ADR 0040)               |
| Clients Windows et Android                | `apps/desktop` (Tauri 2 : `apps/web` embarqué, relais `/api/` avec jeton), tickets de synchro (ADR 0041)      |
| IA : assistant, rédaction, images         | `ai/`, `api/v1/ai.py`, `web/src/app/ai*.tsx` (ADR 0032, 0042)                                                 |
| Recherche sémantique                      | `search/semantic.py`, `jobs/semantic.py`, pgvector (ADR 0033)                                                 |

| Préparé dès la V1                  | Comment                                                                                  |
| ---------------------------------- | ---------------------------------------------------------------------------------------- |
| Historique et voyage dans le temps | Mises à jour en ajout seul + instantanés                                                 |
| Liens entrants, graphe             | Projection `page_links` (module `links`, ADR 0056) ; graphe pas encore écrit             |
| Groupes, droits par page           | ACL générique avec héritage                                                              |
| Miroir en fichiers ouverts         | Projection Markdown prévue (module `mirror` et volume `mirror`, pas encore écrits)       |
| Blocs enfichables, extensions      | Registre de blocs utilisé par les blocs de base eux-mêmes                                |
| Clients natifs                     | Tauri autour de `apps/web` : Windows et Android faits (ADR 0041), iOS sur le même relais |

## 9. Risques et points ouverts

- **Droits relus avec retard sur une autre instance.** Le rôle est gardé 30 secondes en mémoire. Avec plusieurs processus API, un retrait de droits fait sur l'un ne s'applique aux connexions de l'autre qu'après ce délai. La V1 n'a qu'un processus API ; la diffusion entre instances (phase 2) devra aussi porter ces changements.
- **Limite de tentatives en mémoire.** Elle vaut par processus et repart de zéro au redémarrage. C'est suffisant pour une instance, qui n'a qu'un processus API (la synchro l'exige déjà) ; à plusieurs instances, il faudra la stocker dans Postgres (#148). Une tentative est comptée avant la vérification du mot de passe et rendue si elle réussit : des requêtes parallèles ne dépassent pas la limite (#205). Les échecs sont limités par adresse, par compte et réseau (/24 en IPv4, /48 en IPv6), et par compte tous réseaux confondus : au-delà de 50 en un quart d'heure, les connexions du compte sont ralenties, puis refusées au-delà de 100 (#469, #523). Un réseau où le compte s'est connecté depuis moins de 30 jours échappe à ces deux dernières limites : les échecs venus d'ailleurs ne bloquent pas son propriétaire. Cette mémoire des réseaux connus est aussi en mémoire.
- **Calcul Argon2 plafonné.** Les vérifications de mot de passe tournent dans un pool de threads dédié (autant que de processeurs, 4 au plus) avec une file courte ; au-delà, l'API répond 503 avec `Retry-After` (#205).
- **Pas de récupération de mot de passe par e-mail.** Le serveur n'envoie de courriels que pour les alertes de sauvegarde : l'administrateur de la machine utilise `trameo reset-password`, ou donne un mot de passe temporaire depuis l'application.
- **Présence limitée.** Un message de présence (awareness) de plus de 64 Kio ferme la connexion ; au-delà de 120 messages d'affilée puis 30 par seconde et par connexion, les suivants sont ignorés au lieu d'être relayés (#206).
- **Abonnements en attente.** Une page jamais rattachée à un arbre (client défaillant) reste en attente jusqu'à la déconnexion, dans la limite de 256 par connexion.
- **Attributs ajoutés par une version plus récente d'un bloc.** Un bloc connu dont un attribut est inconnu (module plus récent sur un autre appareil) perd cet attribut si on modifie ce bloc précisément. Les blocs inconnus, eux, sont entièrement conservés. Les migrations prévues par `version` traiteront ce cas.
- **Confiance dans les modules.** Un module s'exécute avec les droits de Trameo, dans le navigateur comme sur le serveur. L'installation à chaud (phase 3) demandera un modèle de confiance.
- **Taille du bundle.** L'éditeur complet porte le JavaScript à environ 1 Mo (320 Ko gzip). Il faudra découper le chargement (éditeur et modules à la demande) avant les clients natifs.
- **Documents des pages supprimées.** La suppression définitive retire la page de l'arbre, mais pas les lignes de son document dans `doc_updates`. Une tâche du worker devra purger les documents absents de la projection, après un délai de grâce.
- **Pages de démonstration de l'étape 3.** Les documents `bienvenue` et `notes` restent en base, mais aucune page de l'arbre n'y renvoie, et la synchro les refuse désormais.
- **Désabonnement.** Le protocole n'a pas encore de message pour se désabonner d'un document : le serveur ne libère une salle qu'à la déconnexion. Un client qui ouvre beaucoup de pages garde donc ses abonnements jusqu'à la fin de sa connexion.

- **Python 3.15.** Les dépendances testées fonctionnent sous la 3.15.2 (section 4.5). Il reste à contrôler les paquets qui s'ajouteront plus tard.
- **TypeScript 7.** Le compilateur natif ne s'utilise que pour vérifier les types. Il n'expose plus l'API JavaScript du compilateur (`ts.factory`…), ce qui casse les outils qui en dépendent. C'est le cas d'`openapi-typescript` : le hook `.pnpmfile.cjs` lui fournit TypeScript 5.9 en dépendance directe, tandis que le projet reste vérifié avec TypeScript 7. Tout nouvel outil de ce type s'ajoute à la liste `NEEDS_TS5` de ce fichier.
- **Taille des documents Yjs.** Le compactage et les instantanés sont à mesurer sur des pages de plus de 10 000 blocs avant la phase 2.
- **Bases de données (phase 2).** Le modèle est fixé par l'ADR 0007 : un document Yjs par base (schéma, vues, valeurs), les lignes étant des pages. Une très grosse base ferait un gros document : il faudra mesurer, et découper par tranches de lignes si besoin.
- **Fichiers servis par le domaine de l'application.** Ils sont isolés par `Content-Security-Policy: sandbox` et `nosniff`, sauf le PDF, que le lecteur du navigateur ne sait pas ouvrir isolé (ADR 0008). Un domaine séparé pour les fichiers serait plus sûr, au prix d'un second nom de domaine à configurer.
- **Fichier envoyé dont la page n'arrive jamais** (appareil perdu avant d'avoir synchronisé la page) : supprimé après le délai de grâce. À l'inverse, les fichiers cités par une version passée d'une page restent tant que la page existe ([ADR 0035](adr/0035-page-history.md)).
- **Appareils au schéma 1.** Une version antérieure à l'étape 7 voit un dossier comme une page ; l'ouvrir lui créerait un document de contenu vide, sans autre effet.
- **Synchro sans serveur sur le réseau local.** Elle reste compatible avec ce modèle (échange direct de mises à jour Yjs), mais ce n'est pas prévu avant la phase 3.
