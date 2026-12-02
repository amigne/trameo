# ADR 0008 — Fichiers joints et blocs médias

- **Statut** : accepté
- **Date** : 2026-11-30

## Contexte

Les pages doivent pouvoir contenir des images, des fichiers, des PDF, du son et de la vidéo. C'est aussi un préalable à l'import (étape 8) : Notion, AFFiNE, Obsidian, Joplin et Confluence ont tous des pièces jointes.

Contraintes :

- l'édition hors ligne doit continuer de marcher, y compris quand on ajoute un fichier ;
- un fichier ne doit jamais pouvoir exécuter de script avec les droits de l'application ;
- les fichiers dont plus aucune page ne se sert doivent disparaître, sans risque de perdre ceux qu'une annulation ou une page à la corbeille peut faire revenir ;
- la sauvegarde (étape suivante) doit pouvoir les copier simplement.

## Décision

### Identifiant créé par le client, contenu rangé par empreinte

- Le client donne à chaque fichier joint un **UUID**, avant tout envoi. Le bloc est écrit dans la page tout de suite, avec cet identifiant (`fileId`), le nom, le type et la taille. L'envoi suit dès que le réseau le permet.
- L'envoi est un `PUT /api/v1/workspaces/{espace}/files/{id}?name=…`, corps brut, rejouable : renvoyer le même contenu sous le même identifiant répond 200 ; un autre contenu, ou un identifiant déjà pris dans un autre espace, répond 409.
- Le contenu est rangé par **empreinte SHA-256** (`blobs`), une seule fois même s'il est joint dix fois. La table `attachments` relie un identifiant à son espace, son nom, son type, sa taille et son contenu.
- **Stockage** : derrière une interface (`FileStorage`). La V1 écrit sur disque (`TRAMEO_FILES_DIR`, volume `files`) : `sha256/ab/cd/<empreinte>`, écrit dans un fichier temporaire puis renommé. Un stockage S3 pourra s'ajouter sans changer le reste.
- **Taille maximale** : `TRAMEO_MAX_UPLOAD_MB` (100 Mo par défaut), annoncée par `GET /api/v1/instance` pour que le client refuse avant d'envoyer.

### Hors ligne

- Un fichier ajouté est gardé dans le navigateur (IndexedDB) jusqu'à ce que le serveur l'ait reçu, et affiché depuis cette copie locale.
- La file d'envoi reprend au retour du réseau et au rechargement de la page. Une erreur définitive (fichier trop gros, plus de droit d'écriture) s'affiche sur le bloc.
- Un autre appareil voit le bloc avant le fichier : il affiche « pas encore envoyé » et réessaie.

### Lecture : droits et sécurité

- `GET /api/v1/files/{id}` : autorisé si l'on peut lire l'espace du fichier, **ou** un espace dont une page contient ce fichier avec une citation accordée (voir l'amendement ci-dessous). Un bloc copié d'un espace à l'autre reste donc lisible, sans copie du contenu.
- Réponses : `X-Content-Type-Options: nosniff` et `Content-Security-Policy: sandbox` (un SVG ou un HTML ne peut exécuter aucun script). Seuls les images, l'audio, la vidéo et le PDF s'affichent en ligne ; tout le reste est envoyé en téléchargement (`Content-Disposition: attachment`). Les requêtes partielles (`Range`) sont acceptées pour la lecture des vidéos.
- **PDF** : le lecteur PDF des navigateurs ne s'ouvre pas dans un contexte isolé. Le PDF est donc servi sans `sandbox`, mais avec `frame-ancestors 'self'` pour ne s'afficher que dans Trameo. Les lecteurs PDF de Chrome et de Firefox n'exécutent pas les scripts d'un PDF avec les droits du site.
- Le contenu d'un identifiant ne change jamais : réponse en cache privé d'un an, `ETag` = empreinte.

### Blocs

Cinq blocs du module de base, avec un attribut commun `fileId` :

| Bloc    | Affichage                                             | Contenu | Markdown                       |
| ------- | ----------------------------------------------------- | ------- | ------------------------------ |
| `image` | image, largeur réglable, alignement, texte alternatif | légende | `![alt](fichiers/…)` + légende |
| `video` | lecteur du navigateur                                 | légende | `[nom](fichiers/…)` + légende  |
| `audio` | lecteur du navigateur                                 | légende | `[nom](fichiers/…)` + légende  |
| `pdf`   | visionneuse intégrée, hauteur réglable                | —       | `[nom](fichiers/…)`            |
| `file`  | carte : icône, nom, taille, téléchargement            | —       | `[nom](fichiers/…)`            |

- **Convention pour tous les modules** : un attribut de nœud nommé `fileId` désigne un fichier joint. Le serveur s'en sert pour les références et l'export, quel que soit le bloc. Un module tiers qui joint des fichiers n'a rien d'autre à faire.
- **Accès aux fichiers depuis un bloc** : l'éditeur reçoit un `FileHost` (envoyer, adresse, état), que les blocs lisent dans le stockage de l'éditeur. L'éditeur ne connaît ni l'API ni IndexedDB.
- **Coller et déposer** un fichier dans l'éditeur crée le bloc adapté à son type. Le menu « / » propose les cinq blocs (rubrique « Médias »).
- **Chemin dans l'export** : `fichiers/<8 premiers caractères de l'id>-<nom nettoyé>`, calculé de la même façon des deux côtés (cas partagés de `fixtures/blocks`).

### Références et nettoyage

- Le serveur relève les `fileId` de chaque page modifiée (projection `attachment_refs`, comme celle de l'arbre, quelques secondes après la dernière modification).
- Le worker fait le ménage chaque heure, en deux temps :
  1. un fichier joint qu'aucune page existante ne contient (page à la corbeille comprise) est **marqué** ; un fichier de nouveau utilisé perd sa marque ;
  2. un fichier marqué depuis plus de **30 jours** (`TRAMEO_FILES_GRACE_DAYS`) est supprimé, puis le contenu que plus aucun fichier joint n'utilise.
- Le délai couvre l'annulation, une page supprimée par erreur puis recréée, et un appareil hors ligne dont la page n'est pas encore arrivée.
- Le contenu (`blobs`) et son fichier sur disque sont écrits et effacés sous un même verrou PostgreSQL (`pg_advisory_xact_lock` sur l'empreinte) : un envoi et un ménage simultanés du même contenu ne peuvent pas se croiser.

### Export

`GET /api/v1/pages/{id}/archive` renvoie un zip : la page en Markdown et ses fichiers dans `fichiers/`. L'export Markdown seul garde les mêmes liens relatifs.

## Conséquences

- Le volume `files` fait partie de la sauvegarde, avec la base : l'un ne va pas sans l'autre.
- L'historique des versions (phase 2) devra garder les fichiers des versions conservées : le ménage tiendra compte des instantanés retenus.
- Pas encore de vignettes ni de quotas par espace. Les vignettes s'ajouteront dans le worker sans changer le format des blocs.
- Un fichier envoyé mais dont la page n'arrive jamais (appareil perdu) est supprimé après le délai.

## Options écartées

- **Fichiers dans le document Yjs** : ils seraient renvoyés à chaque synchro et alourdiraient l'historique pour toujours.
- **Identifiant donné par le serveur** : impossible d'écrire le bloc hors ligne, ou il faudrait réécrire le document à l'envoi.
- **Envoi en `multipart/form-data`** : un corps brut se lit en flux sans dépendance de plus, et le nom passe en paramètre.
- **Domaine séparé pour les fichiers** (comme les grands services) : plus sûr encore, mais impose un deuxième nom de domaine et un deuxième certificat à chaque installation. `sandbox` et `nosniff` suffisent pour une instance auto-hébergée.
- **Comptage de références au fil de l'eau** : fragile face aux annulations, aux copier-coller et aux appareils hors ligne. Le marquage périodique se recalcule toujours à partir de l'état réel.

## Amendment (2026-12-02): granted citations

The rule above trusted any citation: knowing a file id was enough to read the file, by writing it in a page of one's own workspace (or in a zip export). A former member of a workspace kept access to every file they had seen.

- A citation (`attachment_refs`) of a file from another workspace now gives read access only once **granted**: every account that wrote the page during the projection window could read the file at that moment. A citation not granted is checked again at the next change of the page; a granted one stays granted (the copy keeps working, as before).
- The server writes for nobody but itself; an import writes for the account that started it, so an archive cannot cite a foreign file either.
- The zip export of a page leaves out a file of another workspace that the reader cannot read.
- Citations recorded before this change start ungranted.
