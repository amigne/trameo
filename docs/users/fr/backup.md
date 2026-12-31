# Sauvegarder et restaurer une instance Trameo

Trameo sauvegarde chaque nuit toute l'instance : comptes, espaces, pages, droits et fichiers joints. Chaque sauvegarde est aussitôt _restaurée dans une base jetable et contrôlée_. Une sauvegarde n'est marquée « prouvée » que si cette restauration a réussi. Si une sauvegarde échoue, ou si aucune sauvegarde prouvée n'a moins de 36 heures, une alerte part.

Ce guide s'adresse à la personne qui administre l'instance.

> Pour déplacer un seul espace vers une autre instance, utilisez un [export](export.md) plutôt qu'une sauvegarde.

## 1. Ce qui est sauvegardé, et où

Le worker écrit dans le volume Docker `backups` (`/data/backups` dans le conteneur) :

```
backups/
  blobs/sha256/…              fichiers joints, partagés par toutes les sauvegardes
  2026-12-01T033000Z/
    db.dump                   base PostgreSQL (pg_dump, compressé)
    db.dump.age               la même, chiffrée (sauvegardes chiffrées, voir § 5)
    manifest.json             contenu, comptages, empreintes
    verification.json         résultat de la preuve
```

- La base est sauvegardée en entier, dans une image cohérente même pendant que les gens écrivent.
- Les fichiers joints ne sont copiés qu'une fois : une sauvegarde ne copie que les nouveaux.
- Les _14 dernières sauvegardes prouvées_ sont gardées. Les échecs sont retirés dès qu'une sauvegarde plus récente est prouvée.

Ce qu'une sauvegarde ne contient _pas_ ; gardez-en une copie ailleurs :

- le fichier `.env`, avec ses clés. Sans la `TRAMEO_SECRETS_KEY` de l'instance, les secrets gardés dans une base restaurée sont illisibles : clés des fournisseurs d'IA, réglages des canaux de notification et des automatisations ;
- les paquets des [modules](administration.md#modules) installés : ils sont dans le volume `modules`, à copier avec le volume `backups` (§ 4).

## 2. Réglages

Dans le fichier `.env`, à côté de `docker-compose.yml` :

| Variable                         | Défaut             | Rôle                                                   |
| -------------------------------- | ------------------ | ------------------------------------------------------ |
| `TRAMEO_BACKUP_CRON`             | `30 3 * * *`       | heure de la sauvegarde quotidienne (format cron, UTC)  |
| `TRAMEO_BACKUP_KEEP`             | `14`               | nombre de sauvegardes prouvées gardées                 |
| `TRAMEO_BACKUP_MAX_AGE_HOURS`    | `36`               | âge au-delà duquel une alerte part                     |
| `TRAMEO_BACKUP_RECIPIENTS`       | —                  | destinataires age qui chiffrent les sauvegardes (§ 5)  |
| `TRAMEO_BACKUP_IDENTITY`         | —                  | identité age qui relit les sauvegardes (§ 5)           |
| `TRAMEO_BACKUP_SIGNING_KEY`      | —                  | clé qui signe les sauvegardes (§ 5)                    |
| `TRAMEO_ALERT_WEBHOOK_URL`       | —                  | adresse qui reçoit les alertes (POST JSON)             |
| `TRAMEO_ALERT_EMAIL`             | —                  | adresse qui reçoit les alertes par courriel            |
| `TRAMEO_SMTP_HOST`, `…_PORT`     | —, `587`           | serveur d'envoi de courriel                            |
| `TRAMEO_SMTP_USER`, `…_PASSWORD` | —                  | identifiants du serveur d'envoi                        |
| `TRAMEO_SMTP_FROM`               | `TRAMEO_SMTP_USER` | expéditeur                                             |
| `TRAMEO_SMTP_SECURITY`           | `starttls`         | `starttls` (587), `tls` (465) ou `none` (relais local) |

Puis :

```bash
docker compose up -d
```

### Alertes

Configurez _au moins un canal_. Sans alerte, une sauvegarde qui échoue en silence ne protège de rien.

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

- Dans Trameo : menu du compte › **Administration** › **Sauvegardes**. On y trouve l'état, la liste des sauvegardes et le détail de chaque preuve. Le bouton **Sauvegarder maintenant** en lance une tout de suite. Un bandeau **Sauvegarde en échec** ou **Sauvegarde en retard** apparaît pour les administrateurs dans la barre latérale.
- En ligne de commande :

  ```bash
  docker compose exec worker trameo backup list
  ```

  ```bash
  docker compose exec worker trameo backup run
  ```

  ```bash
  docker compose exec worker trameo backup verify 2026-12-01T033000Z
  ```

  `run` fait une sauvegarde et la prouve, en affichant chaque contrôle. `verify` prouve de nouveau une sauvegarde existante, et recalcule l'empreinte de tous ses fichiers joints.

### Ce que contrôle la preuve

| Contrôle        | Vérifie                                                                                                          |
| --------------- | ---------------------------------------------------------------------------------------------------------------- |
| dump            | le fichier de la base n'a pas changé depuis la sauvegarde (empreinte SHA-256)                                    |
| fichiers joints | chacun est présent avec la bonne taille ; empreinte recalculée pour les nouveaux et un échantillon de 50 anciens |
| restauration    | le dump se restaure sans erreur dans une base jetable, supprimée ensuite                                         |
| schéma          | la version du schéma restauré est celle de la sauvegarde                                                         |
| comptages       | chaque table a autant de lignes qu'au moment de la sauvegarde                                                    |
| documents       | les documents (jusqu'à 1 000) se relisent, contenu des pages compris                                             |
| sealing         | sauvegardes chiffrées seulement : la base a été chiffrée, et sa copie en clair supprimée                         |

Le compte PostgreSQL doit pouvoir créer une base. C'est le cas avec l'image `postgres` de `docker-compose.yml`.

## 4. Copier les sauvegardes hors de la machine

Une sauvegarde sur le même disque ne protège ni d'une panne de ce disque, ni d'un vol, ni d'un incendie. _Copiez le volume `backups` ailleurs_, chaque jour, après l'heure de la sauvegarde.

Copiez avec lui deux autres éléments, qu'aucune sauvegarde ne contient (§ 1) : le volume `modules`, si des modules sont installés, et le fichier `.env`. Ce fichier contient des clés : gardez sa copie en lieu sûr, à part des sauvegardes.

Le contenu du volume `backups` se prête bien à une copie incrémentale : des dossiers datés et des fichiers qui ne changent jamais. Quelques façons de faire :

- restic ou borg vers un autre serveur ou un stockage objet (S3, B2…), avec chiffrement ;
- rsync vers un NAS :

  ```bash
  rsync -a --delete /var/lib/docker/volumes/trameo_backups/_data/ nas:/sauvegardes/trameo/
  rsync -a --delete /var/lib/docker/volumes/trameo_modules/_data/ nas:/sauvegardes/trameo-modules/
  ```

- monter un partage réseau comme volume `backups` dans `docker-compose.yml`.

Les chemins des volumes dépendent de l'installation de Docker :

```bash
docker volume inspect trameo_backups trameo_modules --format '{{ .Mountpoint }}'
```

## 5. Chiffrer les sauvegardes

Sans réglage, les sauvegardes sont écrites en clair : qui lit leur copie lit tout le contenu de l'instance. Avec des destinataires, la base et les fichiers joints sont chiffrés avec [age](https://age-encryption.org) avant d'être écrits dans le volume `backups`, avec des clés _post-quantiques_. Cette clé est distincte de `TRAMEO_SECRETS_KEY`.

Une clé age a deux parties :

- le _destinataire_ (`age1pq1…`, dans `TRAMEO_BACKUP_RECIPIENTS`) : il chiffre. Plusieurs destinataires peuvent être donnés, séparés par des virgules : chacune de leurs identités ouvre les sauvegardes ;
- l'_identité_ (`AGE-SECRET-KEY-PQ-1…`, dans `TRAMEO_BACKUP_IDENTITY`) : elle déchiffre. Sans elle, le serveur chiffre mais _ne peut pas relire_ ses sauvegardes : quelqu'un qui prend le serveur ne lit pas les sauvegardes déjà faites. Gardez-la ailleurs (gestionnaire de mots de passe, coffre) et ne la donnez au serveur que pour restaurer ; ou mettez-la dans `.env` pour que la preuve puisse restaurer à nouveau les sauvegardes plus anciennes, si le serveur peut lire ses sauvegardes.

Créer une clé :

```bash
docker compose run --rm --no-deps worker trameo backup keys
```

affiche un destinataire (`TRAMEO_BACKUP_RECIPIENTS=…`), son identité (`TRAMEO_BACKUP_IDENTITY=…`) et une clé de signature (voir _Signer les sauvegardes_ plus bas). Mettre le destinataire dans `.env`, puis `docker compose up -d`. Seuls les destinataires post-quantiques sont acceptés (`age1pq1…`, ou `age1tagpq1…` pour une clé matérielle). Le worker refuse de démarrer si une clé est mal recopiée, ou si l'identité n'est pas l'un des destinataires.

> _Perdre l'identité, c'est perdre les sauvegardes chiffrées pour elle._ Gardez-la _hors du serveur et de la copie des sauvegardes_, à au moins deux endroits. Personne ne peut relire une sauvegarde sans elle.

Ce qui change :

- pendant qu'elle est faite et prouvée, la base est écrite en clair dans le dossier de la sauvegarde ; elle est chiffrée (`db.dump.age`), puis la copie en clair est supprimée, dès la fin de la preuve. Les fichiers joints sont chiffrés au moment de leur copie ;
- la preuve d'une nouvelle sauvegarde restaure toujours la base dans une base jetable, avec ou sans l'identité. Le contrôle « sealing » indique que la base a été chiffrée ;
- `trameo backup verify` sur une sauvegarde plus ancienne la déchiffre et la restaure avec l'identité. Sans elle, il contrôle l'empreinte du fichier chiffré et la présence des fichiers joints, mais ne restaure pas : donnez l'identité pour une preuve complète ;
- les sauvegardes faites avant les destinataires restent en clair jusqu'à leur suppression. `verify` et `restore` les refusent : vérifiez que la sauvegarde est bien la vôtre, puis ajoutez `--allow-clear`. Changer de destinataires : les nouvelles sauvegardes copient à nouveau les fichiers joints pour les nouveaux destinataires ; les plus anciennes demandent leur propre identité pour être relues.

### Signer les sauvegardes

Le chiffrement cache le contenu d'une sauvegarde ; il ne prouve pas qui l'a faite. Une restauration ou une preuve exécute ce qu'une sauvegarde contient : une personne qui peut écrire là où elles sont gardées pourrait y glisser la sienne. Avec une clé de signature, Trameo reconnaît ses propres sauvegardes et refuse les autres.

`trameo backup keys` affiche aussi cette clé (`TRAMEO_BACKUP_SIGNING_KEY=…`). Mettez-la dans `.env`, puis `docker compose up -d`. Elle fonctionne avec ou sans chiffrement, et peut s'utiliser seule.

- chaque nouvelle sauvegarde est signée. `verify` et `restore` refusent une sauvegarde qui n'est pas signée avec cette clé, ou qui a été modifiée depuis ;
- les sauvegardes faites avant la clé ne sont pas signées. Vérifiez que la sauvegarde est bien la vôtre, puis ajoutez `--allow-unsigned` ;
- _gardez une copie de la clé avec l'identité_, hors du serveur et de la copie des sauvegardes. Un nouveau serveur en a besoin pour reconnaître les sauvegardes. La perdre ne fait rien perdre : `--allow-unsigned` permet toujours de les restaurer ;
- qui détient la clé peut signer une sauvegarde : créez-en une nouvelle si elle a pu fuiter.

Sans clé de signature, ou avant d'utiliser `--allow-unsigned` :

- ne laissez que le serveur écrire dans le volume `backups` et dans sa copie ; préférez une destination qui refuse de modifier ou de supprimer ce qui s'y trouve déjà ;
- ne restaurez qu'une copie que personne d'autre n'a pu modifier.

### Ouvrir une sauvegarde sans Trameo

Chaque fichier chiffré est un fichier age standard : [age](https://age-encryption.org) 1.3 ou plus récent l'ouvre sur n'importe quelle machine. Avec l'identité dans `key.txt` :

```bash
age -d -i key.txt db.dump.age > db.dump
```

```bash
pg_restore --no-owner --dbname=trameo db.dump
```

Un fichier joint `blobs/sha256/ab/cd/<empreinte>.<id de clé>` s'ouvre de la même façon ; son nom sans l'id de clé est l'empreinte SHA-256 de son contenu.

### Clés de l'ancien format

Avant 0.4.0, les sauvegardes étaient chiffrées avec `TRAMEO_BACKUP_KEY` (clé secrète), ou `TRAMEO_BACKUP_PUBLIC_KEY` et `TRAMEO_BACKUP_PRIVATE_KEY`. Ces clés sont dépréciées :

- réglez `TRAMEO_BACKUP_RECIPIENTS` et gardez les anciennes clés : les nouvelles sauvegardes sont chiffrées avec age, et les anciennes clés ne servent plus qu'à relire les sauvegardes plus anciennes, jusqu'à ce que la rétention les supprime. Retirez-les alors de `.env` ;
- seules, les anciennes clés chiffrent encore les nouvelles sauvegardes, avec un avertissement dans le journal du worker, jusqu'à 0.7.0. Les sauvegardes de l'ancien format restent relisibles jusqu'à 1.0.0.

## 6. Restaurer

La restauration _remplace toute la base_ de l'instance par celle de la sauvegarde, et recopie les fichiers joints manquants. Tout ce qui a été écrit après la sauvegarde est perdu.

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

   Une sauvegarde chiffrée demande l'identité, donnée pour cette seule commande :

   ```bash
   docker compose run --rm --no-deps -e TRAMEO_BACKUP_IDENTITY worker trameo backup restore 2026-12-01T033000Z --yes
   ```

   `-e TRAMEO_BACKUP_IDENTITY` reprend la variable du terminal (par exemple `read -rs TRAMEO_BACKUP_IDENTITY && export TRAMEO_BACKUP_IDENTITY` avant) : elle n'est pas écrite dans `.env`. Une sauvegarde de l'ancien format demande de même `TRAMEO_BACKUP_PRIVATE_KEY`, ou `TRAMEO_BACKUP_KEY` dans `.env`.

4. Redémarrer. L'API migre la base si la sauvegarde vient d'une version plus ancienne de Trameo :

   ```bash
   docker compose up -d
   ```

Quand l'instance chiffre ses sauvegardes, une sauvegarde en clair est refusée, sauf avec `--allow-clear`. Quand elle les signe, une sauvegarde qu'elle n'a pas signée est refusée, sauf avec `--allow-unsigned` (§ 5).

Avant de restaurer, la commande vérifie l'empreinte du dump et de chaque fichier joint ; cela prend un moment quand il y en a beaucoup. Si un fichier manque ou est abîmé, elle s'arrête sans rien toucher, ni dans l'instance ni dans la sauvegarde :

- cherchez ces fichiers dans une autre copie des sauvegardes, et remettez-les dans `blobs/` ; le journal donne leurs empreintes, qui sont aussi leurs noms ;
- sinon, ajoutez `--skip-faulty-files` : tout le reste est restauré, et ces fichiers manqueront dans les pages.

### Ce que voient les appareils après une restauration

Chaque restauration donne à l'instance une nouvelle _génération_. Les appareils gardent une copie locale de leurs pages ; à leur prochaine connexion, ils voient que cette copie appartient à une génération précédente et _ne la renvoient pas_ au serveur :

- s'ils n'ont rien que la sauvegarde ignore, ils effacent leur copie locale et rechargent l'état restauré, sans rien demander ;
- sinon, une fenêtre « L'instance a été restaurée » liste les pages modifiées depuis la sauvegarde (et les fichiers qui n'avaient pas été envoyés). « Télécharger (Markdown) » enregistre la version locale de ces pages dans un fichier ; « Continuer » efface la copie locale et recharge l'état restauré.

Rien n'est fusionné automatiquement : l'état restauré l'emporte. Un onglet resté ouvert, une ancienne version de l'application ou un appareil hors ligne pendant la restauration ne peut pas réintroduire l'ancien état : le serveur refuse sa connexion tant qu'il n'a pas été rechargé. Les comptes restent connectés, sauf ceux dont la session a été ouverte après la sauvegarde.

### Sur une nouvelle machine

1. Installer Trameo comme d'habitude (`.env` avec le _même_ `POSTGRES_PASSWORD` ou un nouveau, peu importe), sans le démarrer. Remettre la même `TRAMEO_SECRETS_KEY` que sur l'ancien serveur : sans elle, les clés des fournisseurs d'IA et les réglages des canaux de notification et des automatisations sont à saisir à nouveau. Pour des sauvegardes chiffrées, remettre les mêmes `TRAMEO_BACKUP_RECIPIENTS`, et donner l'identité à la restauration (§ 6, étape 3). Pour des sauvegardes signées, remettre la même `TRAMEO_BACKUP_SIGNING_KEY`.
2. Créer les volumes, sans rien démarrer :

   ```bash
   docker compose create
   ```

   Puis recopier les sauvegardes dans le volume `backups` (par exemple avec `restic restore` ou `rsync` dans le chemin donné par `docker volume inspect`), et la copie du volume `modules` dans le volume du même nom.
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

Un module qui affiche **Non chargé : son paquet est introuvable** dans **Administration** › **Modules** n'a pas été recopié : recopiez le volume `modules`, puis redémarrez l'API et le worker (`docker compose restart api worker`).

### Exercice de restauration

La preuve automatique restaure chaque sauvegarde, mais pas sur une machine neuve. Une fois par an au moins, faites l'exercice complet sur une machine de test, avec la copie **hors de la machine** : c'est la seule façon de savoir que cette copie est complète.

## 7. Problèmes courants

| Message                                         | Cause et solution                                                                                                                                                                              |
| ----------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `pg_dump a échoué : … server version mismatch`  | client et serveur PostgreSQL de versions majeures différentes ; garder `pgvector/pgvector:1.0.0-pg19-trixie` (PostgreSQL 19) avec cette image                                                  |
| `permission denied to create database`          | le compte PostgreSQL ne peut pas créer la base jetable : lui donner `CREATEDB`                                                                                                                 |
| `… fichier(s) joint(s) absent(s) de l'instance` | le volume `files` a perdu des fichiers : restaurer ceux-ci depuis une sauvegarde précédente                                                                                                    |
| `fichiers joints : … abîmé(s)` (preuve)         | le disque des sauvegardes a corrompu un fichier : il est retiré si l'instance l'a encore, et la sauvegarde suivante le recopie (lancer **Sauvegarder maintenant**) ; vérifier l'état du disque |
| `une sauvegarde est déjà en cours`              | attendre la fin ; un verrou de plus de 6 heures est ignoré (worker arrêté en pleine sauvegarde)                                                                                                |
| `sealed with the key … this instance …`         | la sauvegarde a été chiffrée pour d'autres destinataires ou avec une ancienne clé : les remettre pour la relire                                                                                |
| `… is needed: TRAMEO_BACKUP_IDENTITY …`         | sauvegarde chiffrée : donner `TRAMEO_BACKUP_IDENTITY` (ou `TRAMEO_BACKUP_PRIVATE_KEY` pour l'ancien format) à la commande de restauration                                                      |
| `… signed …`, avec `--allow-unsigned`           | la sauvegarde n'est pas signée avec la clé de cette instance : remettre la bonne `TRAMEO_BACKUP_SIGNING_KEY`, ou voir § 5                                                                      |
| `TRAMEO_BACKUP_RECIPIENTS: only post-quantum…`  | un destinataire age classique (`age1…`) : créer une clé post-quantique avec `trameo backup keys`                                                                                               |
| **Sauvegarde en retard**                        | le worker ne tourne pas, ou les sauvegardes échouent : `docker compose ps`, puis `docker compose logs worker`                                                                                  |
