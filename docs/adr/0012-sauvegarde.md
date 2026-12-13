# ADR 0012 — Sauvegarde qui se prouve

- **Statut** : accepté
- **Date** : 2026-12-01
- Complété par l'[ADR 0047](0047-backup-encryption.md) (chiffrement au repos, amigne/trameo#295).

## Contexte

La V1 promet un serveur auto-hébergé « avec sauvegarde » : « restauration testée automatiquement, alerte en cas d'échec ». Une sauvegarde qu'on n'a jamais restaurée ne prouve rien.

Toutes les données de Trameo tiennent en deux endroits (ADR 0003, ADR 0008) :

- **PostgreSQL** : comptes, espaces, droits, documents Yjs, métadonnées des fichiers, suivi des imports ;
- **le volume `files`** : le contenu des fichiers joints, rangé par empreinte (`sha256/ab/cd/<empreinte>`). Un fichier n'y change jamais.

L'un ne va pas sans l'autre : la base désigne les fichiers par leur empreinte.

Il s'agit de la sauvegarde **de l'instance**, pour la remonter après une panne, une erreur ou un changement de machine. L'export d'un espace vers une autre instance est un autre besoin ([amigne/trameo#11](https://github.com/amigne/trameo/issues/11)).

## Décision

### Contenu et rangement

Le volume `backups` (`TRAMEO_BACKUPS_DIR`, `/data/backups`) contient :

```
backups/
  blobs/sha256/ab/cd/<empreinte>   fichiers joints, partagés par toutes les sauvegardes
  2026-12-01T033000Z/
    db.dump          pg_dump au format « custom » (compressé)
    manifest.json    versions, empreinte du dump, comptages, fichiers attendus
    verification.json résultat de la preuve
  state.json         dernière alerte envoyée (pour ne pas répéter)
```

- **Fichiers joints partagés.** Comme un fichier ne change jamais, chaque sauvegarde ne copie que les nouveaux. L'empreinte est recalculée pendant la copie : un fichier abîmé sur le disque de l'instance est détecté, pas recopié.
- **Les fichiers font foi, pas la base.** L'historique des sauvegardes se lit dans les dossiers, pas dans une table. Restaurer la base ne fait donc pas « oublier » les sauvegardes faites depuis.
- **Hors de la machine** : le dossier ne fait que grandir (fichiers immuables, dossiers datés), ce qui convient à `rsync`, `restic` ou un montage réseau. La copie à l'extérieur reste l'affaire de l'administrateur, et le guide l'explique.

### Une image cohérente

La sauvegarde ouvre une transaction `REPEATABLE READ` et exporte son instantané (`pg_export_snapshot()`). Dans cette même image :

- elle compte les lignes des tables principales ;
- elle relève la liste des fichiers attendus (`blobs` : empreinte et taille) ;
- `pg_dump --snapshot=…` écrit le dump.

Comptages, liste des fichiers et dump décrivent donc exactement le même état, même pendant que les gens écrivent. La copie des fichiers suit le dump. Un fichier attendu ne peut pas disparaître entre-temps : le ménage ne supprime qu'après 30 jours sans référence (ADR 0008).

### La preuve

Juste après chaque sauvegarde, puis sur demande, le worker :

1. vérifie l'empreinte du dump ;
2. crée une base jetable (`trameo_verif_<hasard>`) sur le même serveur PostgreSQL et y restaure le dump avec `pg_restore --exit-on-error` ;
3. contrôle la base restaurée :
   - même version de schéma (Alembic) que le manifeste ;
   - mêmes comptages, table par table ;
   - documents Yjs reconstruits (dernier instantané et mises à jour) : tous jusqu'à 1 000 documents, sinon un échantillon de 1 000 qui comprend toujours le document racine de chaque espace. Le contenu de chaque page est relu comme à l'export ;
4. contrôle les fichiers :
   - chaque fichier attendu est présent avec la bonne taille ;
   - l'empreinte est recalculée pour les fichiers copiés à cette sauvegarde, et pour un échantillon de 50 anciens (usure du disque). Un fichier abîmé est retiré du dossier, pour que la sauvegarde suivante le recopie depuis l'instance ;
5. supprime la base jetable, quoi qu'il arrive.

Le résultat est écrit dans `verification.json`. Une sauvegarde n'est « bonne » que si sa preuve a réussi.

Le compte PostgreSQL doit avoir le droit de créer une base, ce qui est le cas du compte de l'image officielle.

### Planification, rétention, alertes

- **Quand** : chaque jour à 3 h 30 (`TRAMEO_BACKUP_CRON`, format cron, heure UTC), par le worker. Une seule sauvegarde tourne à la fois. Un administrateur peut aussi en lancer une depuis l'interface ou avec `trameo backup run`.
- **Rétention** : les 14 dernières sauvegardes prouvées sont gardées (`TRAMEO_BACKUP_KEEP`). Une sauvegarde échouée est supprimée dès qu'une plus récente est prouvée. La dernière sauvegarde prouvée n'est jamais supprimée. Les fichiers joints qu'aucune sauvegarde gardée n'attend sont ensuite retirés du dossier.
- **Alertes** :
  - par webhook (`TRAMEO_ALERT_WEBHOOK_URL` : JSON `{title, message, status}`, compatible avec ntfy, Gotify, Slack ou Mattermost par un relais) ;
  - et/ou par courriel (`TRAMEO_SMTP_*`, `TRAMEO_ALERT_EMAIL`).

  Une alerte part :
  - quand une sauvegarde ou sa preuve échoue ;
  - quand aucune sauvegarde prouvée n'a moins de 36 heures (`TRAMEO_BACKUP_MAX_AGE_HOURS`), ce qui couvre aussi un worker arrêté, vérifié toutes les heures ;
  - quand tout redevient normal.

  Un même problème n'est signalé qu'une fois par jour.

- **Dans l'interface** : la fenêtre d'administration montre l'état, la liste des sauvegardes et leur preuve, et un bouton « Sauvegarder maintenant ». Un bandeau prévient les administrateurs quand l'état n'est pas bon.

### Restauration

`trameo backup restore <nom>`, API et worker arrêtés (le guide donne les commandes Docker) :

1. vérifie l'empreinte du dump et la présence des fichiers attendus ;
2. restaure la base en une transaction (`pg_restore --clean --if-exists --single-transaction`) ;
3. recopie les fichiers joints manquants dans le volume `files`.

L'option `--yes` est obligatoire : sans elle, la commande décrit ce qu'elle va remplacer et s'arrête.

## Conséquences

- L'image du serveur embarque le client PostgreSQL de la même version majeure que le serveur (19), depuis le dépôt officiel de PostgreSQL. Changer de version majeure de PostgreSQL demandera de changer les deux ensemble.
- Le volume `backups` est monté dans le worker (lecture et écriture) et dans l'API (lecture seule, pour l'état).
- La preuve double brièvement la place de la base sur le serveur PostgreSQL.
- Une sauvegarde sur le même disque ne protège pas d'une panne de ce disque : le guide insiste sur la copie à l'extérieur.

## Options écartées

- **Copie des fichiers de PostgreSQL ou `pg_basebackup`** : liées à la version exacte du serveur. Un dump logique se restaure sur une version plus récente, et se contrôle table par table.
- **Historique des sauvegardes dans une table** : la restauration le remplacerait par celui du jour sauvegardé.
- **Une archive tar par sauvegarde** : chaque sauvegarde recopierait tous les fichiers joints, qui sont l'essentiel du volume.
- **Contrôler en relisant le dump sans le restaurer** (`pg_restore --list`) : ne prouve pas qu'il se restaure.
- **Sauvegarde à la demande seulement** : celle qu'on oublie de faire est celle qui manque.
