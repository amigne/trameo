# Installer et mettre à jour un serveur

Cette page s'adresse à la personne qui gère un serveur Trameo. Le serveur n'a besoin que de [Docker](https://docs.docker.com/engine/install/) avec Compose : la base de données et le serveur web sont fournis avec Trameo.

## Installer

1. Dans un dossier vide, téléchargez les deux fichiers de la dernière version :

   ```bash
   curl -fsSLO https://raw.githubusercontent.com/amigne/trameo/master/docker-compose.yml
   ```

   ```bash
   curl -fsSL -o .env https://raw.githubusercontent.com/amigne/trameo/master/.env.example
   ```

2. Ouvrez `.env` et remplissez `POSTGRES_PASSWORD`, le mot de passe de la base de données. Il n'a pas de valeur par défaut, et rien ne démarre tant qu'il est vide. Choisissez un mot de passe long et aléatoire, avec des lettres et des chiffres seulement : des caractères comme `/`, `@` ou `#` empêchent Trameo de démarrer. Par exemple :

   ```bash
   openssl rand -hex 24
   ```

3. Vérifiez `TRAMEO_VERSION`, la version de Trameo qui sera utilisée.
4. Téléchargez les images, puis démarrez Trameo :

   ```bash
   docker compose pull
   ```

   ```bash
   docker compose up -d
   ```

Sur la machine elle-même, Trameo répond à l'adresse `http://localhost/`. Pour l'ouvrir depuis d'autres appareils, configurez d'abord [HTTPS](#https).

Les autres réglages sont expliqués dans `.env` même : taille des envois, quota de stockage, langue et fuseau horaire, serveur de courriel… Après en avoir changé un, relancez `docker compose up -d`.

## Créer le premier compte

Un nouveau serveur n'a aucun compte. Il écrit un code de configuration dans son journal :

```bash
docker compose logs api | grep -i "setup code"
```

Ouvrez Trameo dans un navigateur, saisissez ce code et créez votre compte : c'est l'administrateur du serveur. Les comptes des autres personnes se créent par [lien d'invitation](administration.md#inviter-quelquun).

## HTTPS

Avec un nom de domaine qui mène à votre serveur, et les ports 80 et 443 accessibles depuis Internet, Trameo obtient et renouvelle son certificat tout seul. Mettez le nom dans `.env`, puis lancez `docker compose up -d` :

```bash
TRAMEO_SITE_ADDRESS=notes.example.org
```

Sans HTTPS, personne ne peut se connecter depuis un autre appareil. Si vous servez volontairement Trameo sans HTTPS, sur un réseau privé, mettez `TRAMEO_SECURE_COOKIES=false`.

### Derrière un autre reverse proxy

Si Traefik, nginx ou un autre proxy s'occupe déjà de HTTPS :

1. Laissez `TRAMEO_SITE_ADDRESS=:80`.
2. Faites pointer le proxy vers le service `caddy`, port 80. `TRAMEO_HTTP_PORT` et `TRAMEO_HTTPS_PORT` changent les ports utilisés sur la machine.
3. Donnez l'adresse ou le réseau du proxy dans `TRAMEO_TRUSTED_PROXIES`, par exemple `172.16.0.0/12`. Sans cela, tout le monde partage la même limite de tentatives de connexion.
4. Lancez `docker compose up -d`.

Pour vérifier, connectez-vous, puis regardez le journal. Il ne doit pas contenir « Request received over plain HTTP in prod » :

```bash
docker compose logs api
```

### Adresse publique

Mettez dans `TRAMEO_PUBLIC_URL` l'adresse à laquelle on ouvre Trameo, par exemple `https://notes.example.org`. Les liens des courriels de notification et les [applications connectées](administration.md#applications-connectées) s'en servent.

## Services facultatifs

- _PDF produit par le serveur_ : `docker compose --profile pdf up -d` démarre aussi le service de rendu, qui demande environ 1 Go de mémoire pendant un rendu. Choisissez ensuite **Produit par le serveur** dans l'onglet [Export PDF](administration.md#export-pdf).
- _Assistant IA et canaux de notification_ : ils ont besoin de `TRAMEO_SECRETS_KEY`, la clé qui chiffre les secrets gardés par Trameo. Créez-la avec la commande ci-dessous, mettez-la dans `.env`, et gardez-en une copie hors du serveur.

  ```bash
  docker compose run --rm api trameo generate-secrets-key
  ```

## Mettre à jour

1. Lisez les [notes de la nouvelle version](https://github.com/amigne/trameo/releases), et celles des versions intermédiaires. Elles disent quand quelque chose doit être changé.
2. Faites une sauvegarde :

   ```bash
   docker compose exec worker trameo backup run
   ```

3. Changez `TRAMEO_VERSION` dans `.env`. Si les notes disent que `docker-compose.yml` a changé, téléchargez-le de nouveau.
4. Téléchargez les images, puis redémarrez :

   ```bash
   docker compose pull
   ```

   ```bash
   docker compose up -d
   ```

La base de données est mise à jour au démarrage du serveur. Lancez toujours `pull` avant `up`. Pour revenir à la version précédente, remettez-la dans `TRAMEO_VERSION`, lancez `docker compose pull`, puis [restaurez la sauvegarde](backup.md#6-restaurer) faite avant la mise à jour.

## Réinitialiser un mot de passe oublié

Un administrateur peut [réinitialiser le mot de passe de tout autre compte](administration.md#comptes). Pour son propre mot de passe, utilisez la ligne de commande du serveur :

```bash
docker compose exec api trameo reset-password <adresse e-mail>
```

## Transformer les anciens liens web en liens de page

Un lien vers une page de Trameo suit cette page quand elle est renommée. Dans les pages écrites avec Trameo 0.4.0 ou une version antérieure, surtout par des outils d'IA et des scripts, certains de ces liens sont de simples liens web : ils ouvrent la page, mais ne la suivent pas. Une commande les transforme en liens de page.

1. Listez ce qui changerait. Rien n'est écrit :

   ```bash
   docker compose exec worker trameo rewrite-page-links
   ```

   La commande donne le nombre de liens de chaque page et de chaque bloc synchronisé. Elle liste aussi les adresses écrites en simple texte : elle ne les change jamais, mais vous pouvez les remplacer à la main.

2. Ouvrez Trameo sur chaque appareil qui peut contenir des modifications faites sans réseau, jusqu'à leur envoi. Un texte tapé hors ligne à côté d'un de ces liens, et envoyé après la commande, pourrait être perdu ou déplacé.

3. [Faites une sauvegarde](backup.md), puis arrêtez l'API et le worker :

   ```bash
   docker compose exec worker trameo backup run
   docker compose stop api worker caddy
   ```

4. Transformez les liens, puis redémarrez :

   ```bash
   docker compose run --rm --no-deps worker trameo rewrite-page-links --yes
   docker compose up -d
   ```

Quand le texte d'un lien est le titre de la page, le lien affiche le nouveau titre après un renommage. Tout autre texte est gardé tel quel. Les liens qui commencent par l'adresse du serveur sont reconnus quand `TRAMEO_PUBLIC_URL` est réglé dans `.env`.

Certains liens sont laissés tels quels, et comptés : ceux en gras ou avec une autre mise en forme, ceux d'un passage commenté, et ceux vers une page qui n'est pas dans le même espace.

## Utiliser une version non publiée

Pour utiliser une branche ou un commit, construisez les images depuis une copie du dépôt. Avec `TRAMEO_BUILD_COMMIT`, la fenêtre « À propos » indique le commit :

```bash
TRAMEO_BUILD_COMMIT=$(git rev-parse HEAD) docker compose up -d --build
```
