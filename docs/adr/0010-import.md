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

- On ne décompresse jamais sur le disque : chaque entrée est lue en mémoire, par son nom normalisé (`..`, chemins absolus et lecteurs Windows refusés).
- Limites : taille de l'archive (`TRAMEO_MAX_IMPORT_MB`, 500 Mo par défaut), taille totale décompressée (dix fois l'archive, 5 Go au plus), nombre d'entrées (50 000), taille d'une page (5 Mo de texte). La taille maximale d'un fichier joint (`TRAMEO_MAX_UPLOAD_MB`) s'applique à chaque pièce jointe ; une pièce trop grosse est ignorée et signalée.
- Le HTML importé n'est jamais interprété par l'interface : il est montré comme du texte dans le bloc importé.

### Sources

| Source   | Archive                                                         | Ce qui est reconnu en plus du Markdown                                                                                                                                    |
| -------- | --------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Markdown | zip de fichiers `.md`                                           | en-tête YAML, liens relatifs, images                                                                                                                                      |
| Obsidian | zip du coffre                                                   | `[[liens]]`, `![[intégrations]]`, encadrés `> [!type]`, `==surlignage==`, tags `#tag`, statuts de tâches, `📅`                                                            |
| Notion   | export « Markdown & CSV » (zip, y compris zips imbriqués)       | identifiants dans les noms, sous-pages, `<aside>` (encadrés), bases en CSV (tableau)                                                                                      |
| Joplin   | export JEX, ou « Markdown + Front Matter »                      | carnets, tags, ressources `:/id`                                                                                                                                          |
| AFFiNE   | instantanés (`.snapshot.json` et `assets/`), ou export Markdown | blocs de BlockSuite (texte, listes, code, encadrés, images, pièces jointes, tableaux, liens entre documents) ; base de données en tableau ; tableau blanc en bloc importé |

Viendront ensuite :

- **8c-2, HTML** : l'export d'un espace Confluence, et l'export HTML de Notion ;
- **8c-3, connecteurs** : un import par l'API du système d'origine, à partir d'un jeton fourni par l'utilisateur (Notion, Confluence Cloud). Le jeton ne sert qu'à l'import en cours et n'est pas conservé.

Le même moteur d'écriture servira : seule la lecture de la source change.

## Conséquences

- La conversion Markdown vers blocs existe désormais côté serveur (`trameo.transfer`). Elle doit suivre les blocs de base : un nouveau bloc qui a une syntaxe Markdown connue doit être ajouté au convertisseur, et vérifié par un cas d'aller-retour.
- Un import volumineux occupe le processus de l'API (conversion dans un thread) : un seul import à la fois.
- L'historique d'annulation d'un client ne contient pas l'import : on le défait en supprimant le dossier.

## Options écartées

- **Import dans le navigateur** : il fonctionnerait hors ligne, mais un coffre de plusieurs gigaoctets ne tient pas dans un onglet, et les fichiers joints devraient passer deux fois par le réseau.
- **Import dans le worker** : le worker n'a pas le hub de synchro, et les clients connectés ne verraient l'arbre changer qu'après reconnexion. On y reviendra si les imports deviennent assez lourds pour gêner l'API ; il faudra alors un canal (`LISTEN/NOTIFY`) vers le hub.
- **Fusion avec des pages existantes** : il est impossible de savoir de façon sûre qu'une note importée « est » une page existante. Un dossier par import est simple à comprendre, et simple à défaire.
- **Abandon de ce qui n'est pas reconnu** : contraire au but. Le bloc importé coûte peu, et rien n'est perdu.
