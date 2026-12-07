# ADR 0010 — Import depuis d'autres systèmes

- **Statut** : accepté
- **Date** : 2026-11-30

## Contexte

Pour adopter Trameo, il faut y faire entrer des notes existantes sans rien perdre. Les systèmes visés sont Obsidian, Notion, Joplin, AFFiNE et Confluence. Ils proposent trois façons de sortir les données :

1. **une archive d'export** : un coffre Obsidian (dossier de Markdown), l'export « Markdown & CSV » ou « HTML » de Notion, l'export JEX ou Markdown de Joplin, l'export « Instantané » ou Markdown d'AFFiNE, l'export HTML d'un espace Confluence ;
2. **une API** : Notion, Confluence Cloud ;
3. **rien d'autre que la page affichée** : à copier-coller, ce que l'éditeur sait déjà faire.

Contraintes :

- l'import ne doit jamais rien écraser : il ajoute ;
- ce que Trameo ne sait pas encore afficher doit être conservé ;
- les clients connectés doivent voir les pages arriver, sans se reconnecter ;
- une archive est une donnée non fiable : chemins piégés, bombes de décompression, fichiers énormes.

## Décision

### Ce qui se passe à l'import

- L'import se fait **sur le serveur**, à partir d'une archive envoyée par l'interface ou par l'API (`POST /api/v1/workspaces/{espace}/imports?source=…`, corps brut). Il faut le droit d'écriture dans l'espace.
- Tout arrive dans **un nouveau dossier** « Import Obsidian — 30 nov. 2026 », à la racine de l'espace ou sous l'élément choisi. Réimporter crée un second dossier : rien n'est fusionné ni remplacé.
- **Structure** : un dossier de l'archive devient un dossier de Trameo. Une page qui a des sous-pages (Notion, carnets imbriqués de Joplin) devient une page avec ses enfants.
- **Contenu** : le Markdown est converti en blocs de Trameo (ADR 0005, 0009), puis écrit dans le document Yjs de chaque page. Les liens internes (`[[Note]]`, `[[Note#Titre]]`, liens relatifs de Notion, `:/id` de Joplin) deviennent des liens de page. Les pièces jointes et les images (`![[image.png]]`, `![](fichier.pdf)`) sont envoyées comme fichiers joints (ADR 0008).
- **Métadonnées** :
  - le titre vient du nom du fichier, ou de l'en-tête YAML (`title:`) ;
  - les tags de l'en-tête et des carnets deviennent des tags de l'espace (ADR 0007) ;
  - la date de création de l'en-tête est reprise ;
  - le reste de l'en-tête est gardé en tête de page, dans un bloc importé.
- **Le bloc importé** (`importedBlock`) garde la **source brute** de tout ce que Trameo ne sait pas convertir : HTML, en-tête YAML, base de données en CSV, syntaxe inconnue. Il affiche cette source, son format et son origine, et on peut le convertir en texte, le copier ou le supprimer. À l'export, il redonne sa source telle quelle. Quand Trameo saura afficher ce contenu, un nouvel import le prendra en charge ; les pages déjà importées gardent le bloc.
- **Rapport** : à la fin, l'import donne le nombre de pages, de dossiers et de fichiers créés, de blocs importés, ainsi que la liste des avertissements (lien introuvable, fichier trop gros, syntaxe non reconnue). Le rapport reste consultable.

### Où et comment il s'exécute

- Dans le **processus de l'API**, en tâche de fond, un import à la fois par instance (les suivants attendent). La lecture et la conversion se font dans un thread, l'écriture passe par le hub de synchro.
- L'écriture des pages suit un ordre qui ne laisse jamais de lien orphelin :
  1. les fichiers joints ;
  2. le contenu des pages (documents neufs, écrits directement dans la base) ;
  3. **une seule** mise à jour de l'arbre et des tags.
     Cette dernière passe par le hub (`SyncHub.apply_server_update`) : les clients connectés la reçoivent, et les projections (arbre, droits, références de fichiers) se mettent à jour comme pour une modification venue d'un client.
- **Suivi** : table `import_jobs` (état, avancement, rapport, avertissements). `GET /api/v1/imports/{id}` donne l'état. Un import interrompu par un redémarrage est marqué « interrompu » au démarrage suivant : on le relance en renvoyant l'archive.
- L'archive est gardée le temps de l'import dans `TRAMEO_FILES_DIR/imports/`, puis supprimée.

### Sécurité de l'archive

- On ne décompresse jamais sur le disque : chaque entrée est lue en mémoire, par son nom normalisé (`..`, chemins absolus et lecteurs Windows refusés). Seule exception : les parties d'un export Notion en plusieurs `.zip` sont recopiées, morceau par morceau et dans la limite de leur taille déclarée, dans un fichier temporaire anonyme du dossier des imports, jamais en mémoire.
- Limites : taille de l'archive (`TRAMEO_MAX_IMPORT_MB`, 500 Mo par défaut), taille totale décompressée (dix fois l'archive, 5 Go au plus), nombre d'entrées (50 000), taille d'une page (5 Mo de texte). La taille maximale d'un fichier joint (`TRAMEO_MAX_UPLOAD_MB`) s'applique à chaque pièce jointe ; une pièce trop grosse est ignorée et signalée.
- Le HTML importé n'est jamais interprété par l'interface : il est montré comme du texte dans le bloc importé.

### Sources

| Source   | Archive                                                                                                                                                    | Ce qui est reconnu en plus du Markdown                                                                                                                                    |
| -------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Markdown | zip de fichiers `.md`                                                                                                                                      | en-tête YAML, liens relatifs, images                                                                                                                                      |
| Obsidian | zip du coffre                                                                                                                                              | `[[liens]]`, `![[intégrations]]`, encadrés `> [!type]`, `==surlignage==`, tags `#tag`, statuts de tâches, `📅`                                                            |
| Notion   | export « Markdown & CSV » (zip, y compris zips imbriqués)                                                                                                  | identifiants dans les noms, sous-pages, `<aside>` (encadrés), bases en CSV (tableau)                                                                                      |
| Joplin   | export JEX, ou « Markdown + Front Matter »                                                                                                                 | carnets, tags, ressources `:/id`                                                                                                                                          |
| AFFiNE   | sauvegarde complète d'un espace (`.affine`, [ADR 0018](0018-affine-workspace-backups.md)), instantanés (`.snapshot.json` et `assets/`), ou export Markdown | blocs de BlockSuite (texte, listes, code, encadrés, images, pièces jointes, tableaux, liens entre documents) ; base de données en tableau ; tableau blanc en bloc importé |

### Connecteur Notion (8c-3)

Notion s'importe aussi **par son API**, ce qui est plus fidèle que son export Markdown : couleurs, colonnes, propriétés des bases, fichiers et liens entre pages arrivent tels quels.

- **Jeton** : celui d'une connexion interne créée par l'utilisateur et partagée avec les pages à importer (`POST /api/v1/workspaces/{espace}/imports/notion`, corps `{"token": …}`). Il est vérifié avant de créer l'import (`GET /users/me`), puis ne vit qu'en mémoire, dans la file des imports, jusqu'à la fin de l'import. Il n'est écrit ni en base, ni dans le journal, ni dans le rapport. Un redémarrage le perd : l'import est alors « interrompu », et l'utilisateur le relance.
- **Lecture** : recherche de tout ce que la connexion voit (pages et sources de données), contenu de chaque page bloc par bloc, bases et leurs lignes. La version de l'API est fixée (`2026-03-11`). Les réponses 429 et 529 sont reprises après `Retry-After`.
- **Arborescence** : une sous-page est rangée à l'endroit où elle apparaît dans le contenu de son parent, y compris dans une colonne ou un bloc repliable. Une page dont le parent n'est pas partagé arrive à la racine du dossier d'import.
- **Bases** : une page avec un tableau de ses lignes (une colonne par propriété), les lignes en sous-pages. Les propriétés d'une ligne sont gardées en tête de sa page, dans un bloc importé YAML, en attendant les propriétés de page (amigne/trameo#4).
- **Fichiers** : ceux hébergés par Notion ont une adresse signée valable une heure ; ils sont téléchargés dès la lecture de leur bloc, dans un dossier propre à l'import (`TRAMEO_FILES_DIR/imports/<import>/`), supprimé à la fin. Le jeton n'est pas envoyé à l'hébergeur des fichiers. Les fichiers hébergés ailleurs restent des liens : le serveur ne va pas chercher d'adresse choisie par le contenu importé.

Le moteur d'écriture est le même que pour une archive : seule la lecture de la source change.

Viendra ensuite l'import de **Confluence** (export HTML d'un espace, puis API), suivi dans amigne/trameo#5. L'export HTML de Notion n'est plus prévu : la connexion le remplace.

## Conséquences

- La conversion Markdown vers blocs existe désormais côté serveur (`trameo.transfer`). Elle doit suivre les blocs de base : un nouveau bloc qui a une syntaxe Markdown connue doit être ajouté au convertisseur, et vérifié par un cas d'aller-retour.
- Un import volumineux occupe le processus de l'API (conversion dans un thread) : un seul import à la fois.
- L'historique d'annulation d'un client ne contient pas l'import : on le défait en supprimant le dossier.

## Options écartées

- **Connexion Notion par OAuth** (intégration publique) : il faudrait déclarer chaque serveur Trameo auprès de Notion, avec une adresse de retour publique. La connexion interne marche pour tout serveur, même sans accès depuis Internet.
- **Garder le jeton Notion pour des imports suivants** : il donne accès à tout ce que la connexion voit. Le redemander à chaque import est plus sûr, et un import n'est pas une synchronisation.

- **Import dans le navigateur** : il fonctionnerait hors ligne, mais un coffre de plusieurs gigaoctets ne tient pas dans un onglet, et les fichiers joints devraient passer deux fois par le réseau.
- **Import dans le worker** : le worker n'a pas le hub de synchro, et les clients connectés ne verraient l'arbre changer qu'après reconnexion. On y reviendra si les imports deviennent assez lourds pour gêner l'API ; il faudra alors un canal (`LISTEN/NOTIFY`) vers le hub.
- **Fusion avec des pages existantes** : il est impossible de savoir de façon sûre qu'une note importée « est » une page existante. Un dossier par import est simple à comprendre, et simple à défaire.
- **Abandon de ce qui n'est pas reconnu** : contraire au but. Le bloc importé coûte peu, et rien n'est perdu.
