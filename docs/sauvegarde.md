# Sauvegarder et restaurer une instance Trameo

Trameo sauvegarde chaque nuit toute l'instance : comptes, espaces, pages, droits et fichiers joints. Chaque sauvegarde est aussitôt **restaurée dans une base jetable et contrôlée**. Une sauvegarde n'est marquée « prouvée » que si cette restauration a réussi. Si une sauvegarde échoue, ou si aucune sauvegarde prouvée n'a moins de 36 heures, une alerte part.

Ce guide s'adresse à la personne qui administre l'instance. Les choix sont expliqués dans l'[ADR 0012](adr/0012-sauvegarde.md) et, pour le chiffrement, l'[ADR 0047](adr/0047-backup-encryption.md). [English version](backup.md).

> Pour déplacer un seul espace vers une autre instance, ce n'est pas la sauvegarde qu'il faut : voir [amigne/trameo#11](https://github.com/amigne/trameo/issues/11).

## 1. Ce qui est sauvegardé, et où

Le worker écrit dans le volume Docker `backups` (`/data/backups` dans le conteneur) :

```
backups/
  blobs/sha256/…              fichiers joints, partagés par toutes les sauvegardes
  2026-12-01T033000Z/
    db.dump                   base PostgreSQL (pg_dump, compressé)
    db.dump.sealed            la même, chiffrée (sauvegardes chiffrées, voir § 5)
    manifest.json             contenu, comptages, empreintes
    verification.json         résultat de la preuve
```

- La **base** est sauvegardée en entier, dans une image cohérente même pendant que les gens écrivent.
- Les **fichiers joints** ne sont copiés qu'une fois : une sauvegarde ne copie que les nouveaux.
- Les **14 dernières sauvegardes prouvées** sont gardées. Les échecs sont retirés dès qu'une sauvegarde plus récente est prouvée.

## 2. Réglages

Dans le fichier `.env`, à côté de `docker-compose.yml` :

| Variable                         | Défaut             | Rôle                                                      |
| -------------------------------- | ------------------ | --------------------------------------------------------- |
| `TRAMEO_BACKUP_CRON`             | `30 3 * * *`       | heure de la sauvegarde quotidienne (format cron, **UTC**) |
| `TRAMEO_BACKUP_KEEP`             | `14`               | nombre de sauvegardes prouvées gardées                    |
| `TRAMEO_BACKUP_MAX_AGE_HOURS`    | `36`               | âge au-delà duquel une alerte part                        |
| `TRAMEO_BACKUP_KEY`              | —                  | clé secrète de chiffrement des sauvegardes (§ 5)          |
| `TRAMEO_BACKUP_PUBLIC_KEY`       | —                  | clé publique de chiffrement des sauvegardes (§ 5)         |
| `TRAMEO_ALERT_WEBHOOK_URL`       | —                  | adresse qui reçoit les alertes (POST JSON)                |
| `TRAMEO_ALERT_EMAIL`             | —                  | adresse qui reçoit les alertes par courriel               |
| `TRAMEO_SMTP_HOST`, `…_PORT`     | —, `587`           | serveur d'envoi de courriel                               |
| `TRAMEO_SMTP_USER`, `…_PASSWORD` | —                  | identifiants du serveur d'envoi                           |
| `TRAMEO_SMTP_FROM`               | `TRAMEO_SMTP_USER` | expéditeur                                                |
| `TRAMEO_SMTP_SECURITY`           | `starttls`         | `starttls` (587), `tls` (465) ou `none` (relais local)    |

Puis :

```bash
docker compose up -d
```

### Alertes

Configurez **au moins un canal**. Sans alerte, une sauvegarde qui échoue en silence ne protège de rien.

Une alerte part :

- quand une sauvegarde ou sa preuve échoue ;
- quand aucune sauvegarde prouvée n'a moins de 36 heures (worker arrêté, disque plein…) ;
- quand tout redevient normal.

Un même problème n'est signalé qu'une fois par jour.

Le webhook reçoit :

```json
{
  "title": "Sauvegarde en échec",
  "message": "La sauvegarde 2026-12-01T033000Z a échoué : …",
  "status": "problem"
}
```

`status` vaut `problem` ou `resolved`. Ce format convient directement à [ntfy](https://ntfy.sh) (`https://ntfy.sh/<sujet>`), et à Gotify, Slack, Mattermost ou Discord par un petit relais.

## 3. Suivre les sauvegardes

- **Dans Trameo** : menu du compte › **Administration** › **Sauvegardes**. On y trouve l'état, la liste des sauvegardes et le détail de chaque preuve. Le bouton **Sauvegarder maintenant** en lance une tout de suite. Un bandeau « Sauvegarde en échec » ou « Sauvegarde en retard » apparaît pour les administrateurs dans la barre latérale.
- **En ligne de commande** :

  ```bash
  docker compose exec worker trameo backup list
  ```

  ```bash
  docker compose exec worker trameo backup run
  ```

  ```bash
  docker compose exec worker trameo backup verify 2026-12-01T033000Z
  ```

  `run` fait une sauvegarde et la prouve, en affichant chaque contrôle. `verify` prouve de nouveau une sauvegarde existante.

### Ce que contrôle la preuve

| Contrôle        | Vérifie                                                                                                          |
| --------------- | ---------------------------------------------------------------------------------------------------------------- |
| dump            | le fichier de la base n'a pas changé depuis la sauvegarde (empreinte SHA-256)                                    |
| fichiers joints | chacun est présent avec la bonne taille ; empreinte recalculée pour les nouveaux et un échantillon de 50 anciens |
| restauration    | le dump se restaure sans erreur dans une base jetable, supprimée ensuite                                         |
| schéma          | la version du schéma restauré est celle de la sauvegarde                                                         |
| comptages       | chaque table a autant de lignes qu'au moment de la sauvegarde                                                    |
| documents       | les documents (jusqu'à 1 000) se relisent, contenu des pages compris                                             |

Le compte PostgreSQL doit pouvoir créer une base. C'est le cas avec l'image `postgres` de `docker-compose.yml`.

## 4. Copier les sauvegardes hors de la machine

Une sauvegarde sur le même disque ne protège ni d'une panne de ce disque, ni d'un vol, ni d'un incendie. **Copiez le volume `backups` ailleurs**, chaque jour, après l'heure de la sauvegarde.

Son contenu se prête bien à une copie incrémentale : des dossiers datés et des fichiers qui ne changent jamais. Quelques façons de faire :

- **restic** ou **borg** vers un autre serveur ou un stockage objet (S3, B2…), avec chiffrement ;
- **rsync** vers un NAS :

  ```bash
  rsync -a --delete /var/lib/docker/volumes/trameo_backups/_data/ nas:/sauvegardes/trameo/
  ```

- monter un partage réseau comme volume `backups` dans `docker-compose.yml`.

Le chemin du volume dépend de l'installation de Docker :

```bash
docker volume inspect trameo_backups --format '{{ .Mountpoint }}'
```

## 5. Chiffrer les sauvegardes

Sans réglage, les sauvegardes sont écrites en clair : quiconque lit leur copie lit tout le contenu de l'instance. Avec une clé, la base et les fichiers joints sont chiffrés (AES-256-GCM) avant d'être écrits dans le volume `backups`. Cette clé est distincte de `TRAMEO_SECRETS_KEY`.

Deux façons, au choix :

- **une clé secrète** (`TRAMEO_BACKUP_KEY`) : le serveur chiffre et sait relire ses sauvegardes. La preuve et la restauration fonctionnent comme sans chiffrement. La copie hors de la machine est protégée, pas le serveur lui-même.
- **une clé publique** (`TRAMEO_BACKUP_PUBLIC_KEY`) : le serveur chiffre mais **ne peut pas relire** ses sauvegardes. La clé privée est gardée ailleurs (gestionnaire de mots de passe, coffre) et n'est donnée au serveur que pour restaurer. Quelqu'un qui prend le serveur ne lit pas les sauvegardes déjà faites.

Créer les clés :

```bash
docker compose run --rm --no-deps worker trameo backup keys
```

affiche une clé publique (`TRAMEO_BACKUP_PUBLIC_KEY=…`) et sa clé privée (`TRAMEO_BACKUP_PRIVATE_KEY=…`). Avec `--secret`, une clé secrète (`TRAMEO_BACKUP_KEY=…`). Mettre la clé secrète ou la clé publique dans `.env` (une seule des deux), puis `docker compose up -d`. Le worker refuse de démarrer si une clé est mal recopiée.

> **Perdre la clé, c'est perdre les sauvegardes chiffrées avec elle.** Gardez la clé secrète, ou la clé privée, **hors du serveur et de la copie des sauvegardes**, à au moins deux endroits. Personne ne peut relire une sauvegarde sans elle.

Ce qui change :

- pendant qu'elle est faite et prouvée, la base est écrite en clair dans le dossier de la sauvegarde ; elle est chiffrée, puis la copie en clair est effacée, dès la fin de la preuve. Les fichiers joints sont chiffrés dès leur copie ;
- la preuve d'une nouvelle sauvegarde restaure toujours la base dans une base jetable, avec l'une ou l'autre clé. Le contrôle « sealing » dit que la base a été chiffrée ;
- `trameo backup verify` sur une sauvegarde plus ancienne déchiffre et restaure avec la clé secrète. Avec la clé publique seule, il contrôle l'empreinte du fichier chiffré et la présence des fichiers joints, mais ne restaure pas : donnez la clé privée pour une preuve complète ;
- les sauvegardes faites avant la clé restent en clair jusqu'à leur retrait. Changer de clé : les nouvelles sauvegardes recopient les fichiers joints avec la nouvelle clé ; les anciennes demandent l'ancienne clé pour être relues.

## 6. Restaurer

La restauration **remplace toute la base** de l'instance par celle de la sauvegarde, et recopie les fichiers joints manquants. Tout ce qui a été écrit après la sauvegarde est perdu.

1. Choisir la sauvegarde (de préférence une sauvegarde « ok », c'est-à-dire prouvée) :

   ```bash
   docker compose exec worker trameo backup list
   ```

2. Arrêter l'API et le worker (la base reste démarrée) :

   ```bash
   docker compose stop api worker caddy
   ```

3. Restaurer. Sans `--yes`, la commande décrit ce qu'elle va faire et s'arrête :

   ```bash
   docker compose run --rm --no-deps worker trameo backup restore 2026-12-01T033000Z --yes
   ```

   Une sauvegarde chiffrée avec la clé publique demande la clé privée, donnée pour cette seule commande :

   ```bash
   docker compose run --rm --no-deps -e TRAMEO_BACKUP_PRIVATE_KEY worker trameo backup restore 2026-12-01T033000Z --yes
   ```

   `-e TRAMEO_BACKUP_PRIVATE_KEY` reprend la variable du terminal (par exemple `read -rs TRAMEO_BACKUP_PRIVATE_KEY && export TRAMEO_BACKUP_PRIVATE_KEY` avant) : elle n'est pas écrite dans `.env`.

4. Redémarrer. L'API migre la base si la sauvegarde vient d'une version plus ancienne de Trameo :

   ```bash
   docker compose up -d
   ```

Avant de restaurer, la commande vérifie l'empreinte du dump et la présence de tous les fichiers joints attendus. Si l'un manque, elle s'arrête sans rien toucher.

### Ce que voient les appareils après une restauration

Chaque restauration donne à l'instance une nouvelle **génération** ([ADR 0019](adr/0019-restore-generation.md)). Les appareils gardent une copie locale de leurs pages ; à leur prochaine connexion, ils voient que cette copie appartient à une génération précédente et **ne la renvoient pas** au serveur :

- s'ils n'ont rien que la sauvegarde ignore, ils effacent leur copie locale et rechargent l'état restauré, sans rien demander ;
- sinon, une fenêtre « L'instance a été restaurée » liste les pages modifiées depuis la sauvegarde (et les fichiers qui n'avaient pas été envoyés). « Télécharger (Markdown) » enregistre la version locale de ces pages dans un fichier ; « Continuer » efface la copie locale et recharge l'état restauré.

Rien n'est fusionné automatiquement : l'état restauré l'emporte. Un onglet resté ouvert, une ancienne version de l'application ou un appareil hors ligne pendant la restauration ne peut pas réintroduire l'ancien état : le serveur refuse sa connexion tant qu'il n'a pas été rechargé. Les comptes restent connectés, sauf ceux dont la session a été ouverte après la sauvegarde.

### Sur une nouvelle machine

1. Installer Trameo comme d'habitude (`.env` avec le **même** `POSTGRES_PASSWORD` ou un nouveau, peu importe), sans le démarrer. Pour des sauvegardes chiffrées, remettre la même `TRAMEO_BACKUP_KEY`, ou la même `TRAMEO_BACKUP_PUBLIC_KEY` et la clé privée pour la restauration.
2. Recopier les sauvegardes dans le volume `backups` (par exemple avec `restic restore` ou `rsync` dans le chemin donné par `docker volume inspect`).
3. Démarrer seulement la base, puis restaurer et tout démarrer :

   ```bash
   docker compose up -d --wait postgres
   ```

   ```bash
   docker compose run --rm --no-deps worker trameo backup restore 2026-12-01T033000Z --yes
   ```

   ```bash
   docker compose up -d
   ```

Les comptes, mots de passe, espaces et droits sont ceux de la sauvegarde.

### Exercice de restauration

La preuve automatique restaure chaque sauvegarde, mais pas sur une machine neuve. Une fois par an au moins, faites l'exercice complet sur une machine de test, avec la copie **hors de la machine** : c'est la seule façon de savoir que cette copie est complète.

## 7. Problèmes courants

| Message                                         | Cause et solution                                                                                                                                                                       |
| ----------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `pg_dump a échoué : … server version mismatch`  | client et serveur PostgreSQL de versions majeures différentes ; garder `pgvector/pgvector:0.8.7-pg19-trixie` (PostgreSQL 19) avec cette image                                           |
| `permission denied to create database`          | le compte PostgreSQL ne peut pas créer la base jetable : lui donner `CREATEDB`                                                                                                          |
| `… fichier(s) joint(s) absent(s) de l'instance` | le volume `files` a perdu des fichiers : restaurer ceux-ci depuis une sauvegarde précédente                                                                                             |
| `fichiers joints : … abîmé(s)` (preuve)         | le disque des sauvegardes a corrompu un fichier : il est retiré, et la sauvegarde suivante le recopie depuis l'instance (lancer **Sauvegarder maintenant**) ; vérifier l'état du disque |
| `une sauvegarde est déjà en cours`              | attendre la fin ; un verrou de plus de 6 heures est ignoré (worker arrêté en pleine sauvegarde)                                                                                         |
| `sealed with the key … this instance …`         | la sauvegarde a été chiffrée avec une autre clé que celle réglée : remettre l'ancienne clé pour la relire                                                                               |
| `… give the private key`                        | sauvegarde chiffrée avec la clé publique : donner `TRAMEO_BACKUP_PRIVATE_KEY` à la commande de restauration                                                                             |
| « Sauvegarde en retard »                        | le worker ne tourne pas, ou les sauvegardes échouent : `docker compose ps`, puis `docker compose logs worker`                                                                           |
