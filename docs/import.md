# Importer des notes dans Trameo

Trameo importe les notes d'Obsidian, de Notion, de Joplin, d'AFFiNE, et de tout dossier de fichiers Markdown. Les choix techniques sont expliqués dans l'[ADR 0010](adr/0010-import.md).

Il y a trois façons de faire, de la plus simple à la plus automatisée :

| Méthode                                                                                    | Pour qui                     | Disponible                 |
| ------------------------------------------------------------------------------------------ | ---------------------------- | -------------------------- |
| [Exporter, puis importer depuis l'interface](#1-exporter-puis-importer)                    | tout le monde                | oui                        |
| [Envoyer l'archive par l'API de Trameo](#2-importer-par-script)                            | scripts, migrations répétées | oui                        |
| [Lire directement l'API du système d'origine](#3-importer-depuis-lapi-du-système-dorigine) | Notion                       | oui (Confluence : à venir) |

## Ce qu'il faut savoir avant de commencer

- **Rien n'est remplacé.** Chaque import crée un **nouveau dossier**, par exemple « Import Obsidian — Mon coffre — 30 nov. 2026 », à la racine de l'espace courant. Pour recommencer, supprimez ce dossier puis importez de nouveau.
- **Il faut le droit de modifier l'espace** (propriétaire ou éditeur).
- **Taille maximale d'une archive :** 500 Mo par défaut (`TRAMEO_MAX_IMPORT_MB`). Une pièce jointe plus grosse que la limite des fichiers joints (`TRAMEO_MAX_UPLOAD_MB`, 100 Mo par défaut) est ignorée, et signalée dans le rapport. Une note (Markdown, canevas, élément Joplin, instantané AFFiNE) de plus de 20 Mo l'est aussi. Une page de plus de 5 Mo de texte est gardée entière en Markdown brut, dans un bloc importé.
- **Contenu décompressé :** au plus 50 000 entrées, et au plus 5 Go en tout sans dépasser dix fois la taille de l'archive.
- **Quota de stockage :** les fichiers joints d'un import comptent dans le quota de la personne qui importe (`TRAMEO_STORAGE_QUOTA_MB`). Une fois le quota atteint, les fichiers suivants sont ignorés et signalés dans le rapport ; les pages sont importées quand même.
- **Rien n'est perdu.** Ce que Trameo ne sait pas encore afficher (HTML, valeurs d'en-tête imbriquées, canevas, syntaxe inconnue) devient un **bloc importé**, qui garde la source d'origine. On peut le copier, le transformer en bloc de code ou le supprimer.
- **Le rapport** à la fin de l'import liste les pages, dossiers, fichiers et tags créés, ainsi que les avertissements (lien introuvable, fichier trop gros…).
- L'import se fait sur le serveur. Vous pouvez fermer la fenêtre pendant qu'il tourne : il continue.

## 1. Exporter, puis importer

Dans Trameo : menu de l'espace (en haut de la barre latérale) › **Importer des notes…**, choisissez le système d'origine, puis l'archive.

### Obsidian

1. Fermez Obsidian, ou attendez la fin de la synchronisation.
2. Compressez **le dossier du coffre** en `.zip` :
   - Windows : clic droit sur le dossier › _Envoyer vers_ › _Dossier compressé_ ;
   - macOS : clic droit › _Compresser_ ;
   - Linux : `zip -r coffre.zip "Mon coffre"`.
3. Dans Trameo, choisissez **Obsidian**, puis l'archive.

Le dossier `.obsidian/` (réglages, modules) et la corbeille `.trash/` sont ignorés.

| Dans Obsidian                                           | Dans Trameo                                                                                                                                                              |
| ------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Dossiers                                                | dossiers                                                                                                                                                                 |
| `[[Note]]`, `[[Note\|alias]]`, `[[dossier/Note]]`       | liens de page                                                                                                                                                            |
| `[[Note#Titre]]`                                        | lien vers ce titre de la page                                                                                                                                            |
| `[[Note#^bloc]]`                                        | lien vers ce bloc de la page (#37)                                                                                                                                       |
| `texte ^bloc`, `^bloc` seul après un bloc               | identifiant du bloc (cible des liens `#^bloc`)                                                                                                                           |
| `![[image.png]]`, `![[document.pdf]]`                   | image, PDF, vidéo, son ou fichier joint                                                                                                                                  |
| `![[Autre note]]`, `![[Note#Titre]]`, `![[Note#^bloc]]` | lien vers la note, le titre ou le bloc ; le contenu n'est pas copié (#37)                                                                                                |
| `> [!warning]- Titre`                                   | encadré (ton, titre, repliable)                                                                                                                                          |
| `==surligné==`                                          | surlignage                                                                                                                                                               |
| `#tag` dans le texte, `tags:` de l'en-tête              | tags de la page                                                                                                                                                          |
| `- [/]`, `- [-]`, `- [>]`…                              | tâche en cours, annulée, ou statut conservé                                                                                                                              |
| `📅 2026-12-01`                                         | échéance de la tâche                                                                                                                                                     |
| `$x^2$`, `$$…$$`                                        | formules                                                                                                                                                                 |
| `[^1]`                                                  | notes de bas de page                                                                                                                                                     |
| En-tête YAML (`aliases`, `status`…)                     | propriétés de la page (nombre, date, case à cocher, lien, liste…) ; une valeur vide garde la propriété sur la page, vide (ADR 0017) ; valeurs imbriquées en bloc importé |
| `banner` / `cover` (Banners, Pixel Banner)              | couverture de la page (image du coffre ou adresse `https`), avec sa position (`banner_y`, `banner-y`)                                                                    |
| Fichiers `.canvas`                                      | page avec le canevas gardé en JSON                                                                                                                                       |

Un retour à la ligne simple reste un retour à la ligne, comme dans Obsidian.

### Notion

Pour Notion, préférez la **connexion à Notion** ([section 3](#3-importer-depuis-lapi-du-système-dorigine)) : elle reprend les couleurs, les colonnes, les propriétés des bases et les fichiers, sans export à télécharger. L'archive reste possible :

1. **Paramètres** › **Espace de travail** › **Général** › **Exporter tout le contenu** (ou, pour une seule page : menu `•••` de la page › **Exporter**).
2. Format : **Markdown & CSV**. Cochez **Inclure les sous-pages** et **Créer des dossiers pour les sous-pages**.
3. Notion envoie un lien de téléchargement par courriel. Importez le `.zip` tel quel, sans le décompresser, même s'il contient plusieurs parties (`Part-1.zip`…).

| Dans Notion                    | Dans Trameo                                                    |
| ------------------------------ | -------------------------------------------------------------- |
| Pages et sous-pages            | pages et sous-pages (les identifiants sont retirés des titres) |
| Liens entre pages              | liens de page                                                  |
| Encadrés (`<aside>`)           | encadrés, avec leur émoji                                      |
| Bases de données               | page avec un tableau ; les lignes en sont les sous-pages       |
| Images et fichiers de l'export | fichiers joints                                                |
| Images hébergées ailleurs      | bloc importé (Trameo ne télécharge pas d'image externe)        |

Les vues et les formules des bases ne sont pas reprises : les bases de données arriveront en phase 2.

### Joplin

1. **Fichier** › **Exporter tout** › **JEX - Joplin Export File**.
2. Dans Trameo, choisissez **Joplin**, puis le fichier `.jex`.

| Dans Joplin                  | Dans Trameo                       |
| ---------------------------- | --------------------------------- |
| Carnets et sous-carnets      | dossiers                          |
| Notes                        | pages, avec leur date de création |
| Tags                         | tags                              |
| Ressources (`:/identifiant`) | fichiers joints                   |
| Liens vers d'autres notes    | liens de page                     |

L'export **MD - Markdown + Front Matter** (un dossier) fonctionne aussi : compressez-le en `.zip` et choisissez **Joplin**. Le JEX reste préférable, car il garde les tags et les liens entre notes de façon sûre.

### AFFiNE

Deux possibilités : la **sauvegarde complète** d'un espace (recommandée), ou l'export document par document.

**Sauvegarde complète d'un espace (recommandée)**

1. Dans l'**application de bureau** d'AFFiNE, ouvrez l'espace (local, ou synchronisé avec un serveur AFFiNE). Réglages de l'espace › **Stockage et exportation** › **Sauvegarde complète** (« Full Backup »). Pour un espace synchronisé, AFFiNE propose d'abord de tout télécharger : acceptez, puis lancez la sauvegarde. Vous obtenez un fichier `<nom de l'espace>_<identifiant>.affine`.
2. Dans Trameo, choisissez **AFFiNE**, puis ce fichier `.affine`.

Tout l'espace arrive dans le dossier d'import, nommé d'après l'espace (« Import AFFiNE — IT — 2 déc. 2026 ») :

- les **dossiers** de la barre latérale d'AFFiNE deviennent des dossiers, dans le même ordre, avec leurs documents ;
- un document rangé dans aucun dossier, mais cité par un document rangé (lien ou document intégré), devient sa **sous-page**, comme AFFiNE l'affiche sous ce document dans la barre latérale. S'il est cité par plusieurs documents, il va sous le premier, dans l'ordre de la barre latérale, et les autres citations restent des liens ;
- les autres documents arrivent à la racine du dossier d'import ;
- les **tags** gardent leur nom et leur couleur (un tag qui existe déjà dans l'espace garde la sienne) ; la **date de création** est conservée ;
- tous les **fichiers joints** (images, PDF…) sont repris ;
- les **propriétés personnalisées** des documents (texte, nombre, case à cocher, date) deviennent des propriétés de page ; la date d'une page de **journal** devient la propriété « Journal » ;
- la **pleine largeur** est gardée, et les **modèles** d'AFFiNE deviennent des modèles de page ;
- les documents de la **corbeille** d'AFFiNE ne sont pas importés (le rapport les compte) ;
- les **collections** deviennent des collections de Trameo, avec leur liste de pages ajoutées à la main. Leurs règles sur les tags, la date de création, le titre et les propriétés personnalisées (texte, nombre, case à cocher, date) sont reprises ; les autres (favoris, journal, date de modification, « 7 derniers jours »…) sont signalées dans le rapport, et la collection montre alors plus de pages, jamais moins ;
- les raccourcis vers des collections ou des tags rangés dans les dossiers de la barre latérale ne sont pas repris.

Le contenu des documents est converti comme pour l'instantané (tableau ci-dessous). Sur un tableau blanc, les textes libres, les images et les blocs posés sur le canevas suivent aussi, avant le bloc importé qui garde le dessin.

**Instantané d'un document**

1. Ouvrez le document, menu `⋯` en haut à droite › **Exporter** › **Instantané** (« Snapshot »). AFFiNE télécharge un `.zip`.
2. Importez ce `.zip` tel quel, en choisissant **AFFiNE**. Pour plusieurs documents, réunissez leurs `.snapshot.json` et le contenu de leurs dossiers `assets/` dans un même `.zip` : les liens entre ces documents deviennent alors des liens de page.

| Dans AFFiNE                                          | Dans Trameo                                                             |
| ---------------------------------------------------- | ----------------------------------------------------------------------- |
| Titres, texte, gras, italique, souligné, barré, code | identiques                                                              |
| Couleur du texte, surlignage                         | couleur du texte, surlignage                                            |
| Listes à puces, numérotées, imbriquées, tâches       | identiques                                                              |
| Code (langage), citation, séparateur, formules       | identiques                                                              |
| Encadré (émoji, couleur)                             | encadré avec son émoji, ton selon la couleur                            |
| Images (dimensions, légende), pièces jointes (PDF…)  | fichiers joints                                                         |
| Tableau                                              | tableau                                                                 |
| Lien vers un document, document intégré              | lien de page s'il fait partie de l'import, sinon texte et avertissement |
| Base de données                                      | base de données (voir ci-dessous), affichée dans la page                |
| Tableau blanc (mode Edgeless), carte mentale         | bloc importé (JSON) en fin de page, suivi de la liste de ses textes     |
| Alignement (centré, à droite, justifié)              | identique                                                               |
| Discussion avec l'IA d'AFFiNE                        | encadré « Discussion IA », chaque message sous son auteur               |

Une **base de données** d'AFFiNE devient une base de Trameo, sous la page qui l'affiche, et la page la montre au même endroit. Chaque ligne devient une page de la base, avec son contenu ; une ligne qui nomme un document commence par le lien vers ce document. Colonnes : texte, nombre, case à cocher, date, lien (URL), sélection et sélection multiple (avec leurs couleurs), progression (nombre en pourcentage), date de création. Une colonne « membre » devient une colonne « Personne ». AFFiNE n'y garde que ses propres identifiants de comptes, sans nom ni courriel : si la sauvegarde n'en contient qu'un (espace personnel), il est attribué au compte qui importe, et le rapport le dit ; s'il y en a plusieurs, la colonne reste vide et le rapport les liste ([amigne/trameo#26](https://github.com/amigne/trameo/issues/26) permettra de les associer à des membres). Les colonnes « image » et « pièce jointe » deviennent des colonnes « Fichiers », avec leurs fichiers. Les vues tableau, kanban (groupé par la même colonne) et calendrier sont reprises, avec les colonnes masquées, leur largeur, les tris et les filtres. Dans Trameo, tous les filtres d'une vue doivent être vrais : un filtre « ou » de plusieurs conditions, « commence par », « finit par » ou « est l'une des valeurs » avec plusieurs valeurs ne sont pas repris, et le rapport le dit ; la vue montre alors plus de lignes que dans AFFiNE, jamais moins.

L'instantané ne donne pas le nom des tags, ni le rangement des documents dans les dossiers de la barre latérale : préférez la sauvegarde complète pour un espace entier.

**Markdown**

Menu `⋯` › **Exporter** › **Markdown** : un `.zip` avec `index.md` et les images. Il s'importe aussi avec **AFFiNE** (le titre vient du premier titre de la page), mais AFFiNE y **laisse tomber les pièces jointes** (PDF…), les couleurs, les encadrés et les bases de données.

### Autre outil : un dossier de fichiers Markdown

Choisissez **Markdown** et envoyez un `.zip` de fichiers `.md` :

- les dossiers deviennent des dossiers ; un fichier `Page.md` à côté d'un dossier `Page/` devient une page dont les notes du dossier sont les sous-pages ;
- les images et pièces jointes citées par des liens relatifs (`![](images/a.png)`) deviennent des fichiers joints ;
- un en-tête YAML donne le titre (`title:`), les tags (`tags:`), l'icône (`icon:`), la date de création (`created:`) et celle de modification (`updated:`).

Cela convient à la plupart des outils qui exportent en Markdown (Bear, Logseq, Typora, iA Writer, Standard Notes, ou un dépôt Git de documentation).

### Trameo

L'export d'un espace par un de ses propriétaires (menu de l'espace › **Exporter en Markdown…**, [ADR 0029](adr/0029-workspace-markdown-export.md)) se réimporte avec **Markdown** ou **Obsidian** : arborescence, sous-pages, liens entre pages, fichiers joints, tags, icônes, dates et propriétés reviennent. Les bases de données reviennent comme des pages avec un tableau, leurs lignes en sous-pages.

### Confluence

L'import de l'export HTML d'un espace Confluence et l'import par l'API de Confluence sont prévus ([amigne/trameo#5](https://github.com/amigne/trameo/issues/5)). Un espace converti en Markdown par un autre outil s'importe déjà comme **Markdown**.

## 2. Importer par script

L'interface utilise une API publique. Un script peut donc lancer le même import, par exemple pour une migration répétée ou pour importer plusieurs coffres.

**Se connecter** (une session dure 30 jours) :

```bash
curl -c trameo.cookies -H "Content-Type: application/json" \
  -d '{"email": "vous@example.org", "password": "…"}' \
  https://notes.example.org/api/v1/auth/login
```

**Trouver l'identifiant de l'espace** :

```bash
curl -b trameo.cookies https://notes.example.org/api/v1/workspaces
```

**Envoyer l'archive** (corps brut). `source` vaut `obsidian`, `notion`, `joplin`, `affine` ou `markdown` (avec `affine`, le corps peut aussi être une sauvegarde `.affine`) ; `parent_id`, facultatif, place le dossier d'import sous un élément existant :

```bash
curl -b trameo.cookies -X POST \
  -H "Content-Type: application/zip" --data-binary @coffre.zip \
  "https://notes.example.org/api/v1/workspaces/<espace>/imports?source=obsidian&name=coffre.zip"
```

La réponse (`202`) donne l'identifiant de l'import.

**Suivre l'import** jusqu'à `"status": "done"` (ou `failed`) :

```bash
curl -b trameo.cookies https://notes.example.org/api/v1/imports/<import>
```

Le champ `report` contient le nombre de pages, de dossiers et de fichiers créés, et la liste des avertissements. Le champ `folder_id` donne le dossier créé, à ouvrir sur `https://notes.example.org/p/<folder_id>`.

Les derniers imports d'un espace se listent avec `GET /api/v1/workspaces/<espace>/imports`. La description complète de l'API est servie sur `/api/v1/openapi.json`.

## 3. Importer depuis l'API du système d'origine

### Notion

Trameo lit les pages directement dans Notion, à partir du jeton d'une **connexion interne** que vous créez. Le jeton ne sert qu'à l'import en cours : il n'est enregistré nulle part (ni en base, ni dans le journal), et vous pouvez supprimer la connexion dans Notion une fois l'import terminé.

1. Ouvrez le [portail développeur de Notion](https://app.notion.com/developers/connections) (il faut être propriétaire de l'espace Notion ; changez d'espace dans la barre latérale si besoin). Onglet **Developer connections** › **New connection** : donnez un nom, choisissez la méthode **API token**, puis **Create connection**.
2. Onglet **Configuration** : copiez l'**API token** (« ntn_… »). Les capacités par défaut suffisent ; **Read content** est indispensable (**Read user information** garde le nom des personnes mentionnées).
3. **Donnez accès aux pages** : onglet **Content access** › **Edit access**, cochez les pages de premier niveau à importer. Leurs sous-pages et leurs bases suivent. On peut aussi le faire depuis une page : `•••` › **Connections** › **+ Add connection**.
4. Dans Trameo : menu de l'espace › **Importer des notes…** › **Notion** › **Connexion à Notion**, collez le jeton, puis **Importer**.

Le jeton est vérifié tout de suite ; l'import se poursuit ensuite sur le serveur. Il respecte les limites de débit de Notion (3 requêtes par seconde en moyenne pour la plupart des offres) : comptez quelques minutes pour quelques centaines de pages.

| Dans Notion                                                 | Dans Trameo                                                                                                                                                               |
| ----------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Pages, sous-pages, icônes, date de création                 | pages et sous-pages, à leur place dans le contenu ; émojis et icônes natives (couleur comprise) ; icône image (téléversée, émoji personnalisé, image externe) téléchargée |
| Couverture                                                  | couverture de la page : image hébergée par Notion ou de sa galerie téléchargée, autre image gardée par son adresse                                                        |
| Titres, listes, tâches, citations, séparateurs              | blocs équivalents                                                                                                                                                         |
| Gras, italique, souligné, barré, code, couleurs             | marques équivalentes, couleurs du texte et surlignage ; le code ne garde que sa marque                                                                                    |
| Liens et mentions de pages                                  | liens de page                                                                                                                                                             |
| Mentions de personnes                                       | mentions « @Nom » mises en évidence, non reliées à un compte (voir ci-dessous)                                                                                            |
| Mentions de dates (rappels compris)                         | dates, affichées au format de chaque lecteur ; heure convertie en UTC                                                                                                     |
| Blocs et titres repliables                                  | blocs repliables                                                                                                                                                          |
| Onglets                                                     | onglets, avec leur titre et leur icône                                                                                                                                    |
| Encadrés                                                    | encadrés, avec leur émoji ou leur icône ; le ton suit la couleur                                                                                                          |
| Code, formules (bloc et en ligne), tableaux                 | blocs équivalents                                                                                                                                                         |
| Colonnes (2 à 10)                                           | colonnes, avec leur largeur                                                                                                                                               |
| Blocs synchronisés                                          | blocs synchronisés : l'original et ses copies partagent un même contenu ([ADR 0028](adr/0028-synced-blocks.md))                                                           |
| Images, fichiers, PDF, vidéos, sons hébergés par Notion     | fichiers joints                                                                                                                                                           |
| Fichiers hébergés ailleurs, signets, intégrations           | liens (Trameo ne télécharge pas d'adresse externe)                                                                                                                        |
| Bases de données                                            | bases de données Trameo : colonnes typées (options et couleurs comprises), lignes en pages, valeurs dans la base ; une base intégrée à une page y reste affichée          |
| Propriétés d'une ligne                                      | propriétés de la page, du type correspondant (options et couleurs reprises) ; une propriété « Tags » devient des tags                                                     |
| Fichiers et médias (propriété « Fichiers »)                 | propriété « Fichiers » : fichiers hébergés par Notion téléchargés, fichiers externes gardés en liens                                                                      |
| Personnes (propriété « Personne », « Modifié par »)         | propriété « Personne » : chaque personne est reliée au membre de l'espace qui a le même courriel, sinon le même nom ; les autres sont listées dans le rapport             |
| Notes de réunion IA (notes seules)                          | encadré « Notes de réunion » qui contient les notes                                                                                                                       |
| Notes de réunion IA avec résumé, transcription ou événement | bloc importé, signalé ([amigne/trameo#10](https://github.com/amigne/trameo/issues/10))                                                                                    |
| Sommaire                                                    | sommaire                                                                                                                                                                  |
| Fil d'Ariane                                                | non repris : Trameo affiche déjà le chemin (signalé)                                                                                                                      |
| Boutons                                                     | non repris : l'API ne donne pas leurs actions (signalé, [amigne/trameo#9](https://github.com/amigne/trameo/issues/9))                                                     |
| Blocs que l'API ne lit pas (formulaires…)                   | bloc importé, signalé dans le rapport                                                                                                                                     |

**Mentions de personnes.** Une personne de Notion n'a pas de compte Trameo connu : sa mention garde son nom, mais n'est reliée à personne. Elle s'affiche avec une bordure pointillée et l'étiquette « Notion », et son infobulle l'explique. Les mentions tapées dans Trameo (`@`) désignent, elles, un membre de l'espace.

**Icônes natives.** Les icônes du sélecteur de Notion (« Icônes ») sont rapprochées d'une icône de Trameo de même sens, avec leur couleur. Une icône sans équivalent devient un cercle de la même couleur, et son nom figure dans le rapport.

Ne sont pas repris : les vues, filtres et descriptions des bases (les vues arrivent avec [amigne/trameo#17](https://github.com/amigne/trameo/issues/17)), les formules et agrégations (gardées par leur résultat), les commentaires, les pages dans la corbeille de Notion, et les **vues liées** d'une base (seule la base d'origine est lue).

Par script, le même import se lance avec le jeton :

```bash
curl -b trameo.cookies -X POST -H "Content-Type: application/json" \
  -d '{"token": "ntn_…"}' \
  https://notes.example.org/api/v1/workspaces/<espace>/imports/notion
```

### Autres systèmes

Un script peut récupérer l'export du système d'origine, puis l'envoyer à Trameo comme ci-dessus :

- **Joplin** : `joplin export --format jex export.jex` (application en ligne de commande), puis envoyez `export.jex` avec `source=joplin`.
- **Obsidian** : compressez le coffre (`zip -r coffre.zip "Mon coffre"`), puis envoyez-le avec `source=obsidian`.

## En cas de problème

- **« archive illisible »** : le fichier n'est ni un zip ni un tar. Une archive `.rar` ou `.7z` doit être recompressée en `.zip`.
- **« Archive trop volumineuse »** : augmentez `TRAMEO_MAX_IMPORT_MB` (et le délai du proxy si besoin), ou découpez l'export en plusieurs archives (un dossier du coffre à la fois).
- **« interrompu »** : le serveur a redémarré pendant l'import. Supprimez le dossier incomplet s'il existe, puis renvoyez l'archive (ou relancez la connexion à Notion).
- **« Notion a refusé le jeton »** : le jeton est mal copié, ou la connexion a été supprimée. Copiez-le de nouveau depuis la page de la connexion.
- **« La connexion Notion n'a accès à aucune page »** : partagez les pages avec la connexion (`•••` › **Connexions**), puis relancez.
- **Une page manque** : elle n'est pas partagée avec la connexion. Partager une page de premier niveau suffit pour ses sous-pages.
- **Liens introuvables** dans le rapport : la page visée n'était pas dans l'archive (export partiel), ou son nom a changé. Le texte du lien est gardé.
