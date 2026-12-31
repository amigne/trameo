# Importer des notes

Trameo importe les notes d'Obsidian, de Notion, de Joplin, d'AFFiNE, et de tout dossier de fichiers Markdown. Pour reprendre un espace entier d'un autre serveur Trameo, voir [Déplacer un espace vers un autre serveur Trameo](export.md#déplacer-un-espace-vers-un-autre-serveur-trameo). Pour faire d'un tableau une base de données, voir [Importer un fichier CSV](databases.md#importer-un-fichier-csv).

## Lancer un import

1. Cliquez sur le nom de l'espace en haut de la barre latérale, puis sur **Importer des notes…**.
2. Sous **Depuis**, choisissez l'application d'où viennent vos notes. La fenêtre indique comment les exporter depuis celle-ci.
3. Cliquez sur **Choisir l'archive…**, sélectionnez le fichier, puis cliquez sur **Importer**.

Les pages arrivent dans un nouveau dossier de l'espace, nommé d'après la source et le jour : rien n'est remplacé. L'import se poursuit même si vous fermez la fenêtre.

À la fin, un rapport donne le nombre de pages, dossiers, bases de données, fichiers joints et tags créés, et liste les avertissements (un lien dont la page n'était pas dans l'archive, un fichier trop gros…). **Ouvrir le dossier** ouvre les pages importées ; **Importer autre chose** lance un autre import.

![La fenêtre d'import de notes](images/import-notes.png)

### Personnes de l'archive

Quand l'archive nomme, dans des colonnes de personnes, des personnes que Trameo ne reconnaît pas parmi les membres de l'espace (un compte AFFiNE, ou une personne Notion dont ni l'e-mail ni le nom ne correspondent à un membre), l'import attend avant d'écrire quoi que ce soit. La fenêtre liste chaque personne, avec le nombre de valeurs qui la nomment et les colonnes où elles se trouvent. Pour chacune, choisissez un membre de l'espace, ou **Ne pas reprendre**. Pour une sauvegarde AFFiNE qui ne nomme qu'un seul compte, c'est vous qui êtes proposé.

**Continuer** poursuit l'import : les valeurs vont aux membres choisis, et les personnes non reprises sont listées dans le rapport. **Annuler l'import** l'abandonne, et rien n'est écrit. Si vous fermez la fenêtre ou rechargez la page, **Importer des notes…** pose de nouveau la question. Un import laissé sans réponse pendant un jour est abandonné.

![Les personnes d'une archive, pour choisir un membre pour chacune](images/import-people.png)

## Obsidian

Compressez le dossier du coffre en `.zip` (clic droit sur le dossier, « Compresser »), puis importez-le.

Les dossiers, les liens entre notes (titres et blocs compris), les images et pièces jointes, les encadrés, le surlignage, les tags, les statuts et échéances des tâches, les formules, les notes de bas de page, les propriétés de l'en-tête, les alias et les bannières sont repris.

Une note intégrée dans une autre (`![[Note]]`, `![[Note#Titre]]`, `![[Note#^bloc]]`) devient un lien vers cette note, ce titre ou ce bloc : son contenu n'est pas copié.

## Notion

Deux méthodes :

- **Connexion à Notion** (recommandée) : dans le portail développeur de Notion, créez une connexion avec la méthode « API token », donnez-lui accès aux pages à importer, et copiez son jeton dans Trameo. La fenêtre indique chaque étape. Les couleurs, les colonnes, les blocs synchronisés, les bases de données avec leurs colonnes et leurs valeurs, et les fichiers joints sont repris. Le jeton ne sert qu'à cet import : vous pouvez supprimer la connexion dans Notion ensuite.
- **Archive d'export** : dans Notion, Paramètres › Espace de travail › « Exporter tout le contenu », format « Markdown & CSV », puis importez le `.zip` tel quel.

Avec la connexion à Notion, une relation entre deux bases importées reste une relation, et une relation dans les deux sens reçoit aussi sa [colonne relation inverse](databases.md#colonnes-relation-inverse) dans l'autre base. Une agrégation devient une [colonne agrégation](databases.md#colonnes-agrégation) quand Trameo propose sa fonction.

![Les étapes de la connexion Notion](images/import-notion.png)

## Joplin

Dans Joplin, Fichier › Exporter tout › « JEX - Joplin Export File », puis importez le fichier `.jex`. Les carnets deviennent des dossiers ; les notes, les tags, les pièces jointes et les liens entre notes sont repris.

## AFFiNE

Dans l'application de bureau d'AFFiNE, ouvrez les réglages de l'espace › Stockage et exportation › « Sauvegarde complète », puis importez le fichier `.affine`. Les dossiers, les documents, les tags, les fichiers joints, les propriétés, les modèles, les collections et les bases de données sont repris.

Un document seul, exporté en instantané (`.zip`) ou en Markdown, s'importe aussi.

## Markdown

Importez un `.zip` de fichiers `.md` venant de n'importe quel autre outil. Les dossiers deviennent des dossiers, les images et fichiers liés sont joints, et l'en-tête YAML donne le titre, les tags, l'icône et les dates. L'export d'un espace Trameo ([Exporter](export.md#exporter-un-espace-entier)) s'importe aussi ainsi.

## Limitations

- Importer demande le rôle de propriétaire ou d'éditeur dans l'espace.
- La taille d'une archive est limitée par votre serveur ; la fenêtre indique la limite.
- Vous pouvez lancer au plus deux imports à la fois.
- Un import dure au plus 12 heures : passé ce délai, il est arrêté.
- Les fichiers d'un import comptent dans votre quota de stockage, quand votre serveur en fixe un. Une fois le quota atteint, les fichiers restants sont laissés de côté et le rapport d'import les liste.
- Une note de plus de 20 Mo est ignorée, et signalée dans le rapport. Une page de plus de 5 Mo de texte est gardée entière en Markdown, dans un bloc importé.
- Une propriété accepte 200 choix, une page 50 valeurs d'une même propriété (choix, personnes, pages liées ou fichiers), et un texte dans une propriété 2 000 caractères. Le rapport d'import dit combien de valeurs sont laissées de côté ou coupées.
- Une archive contient au plus 50 000 fichiers. Une fois décompressé, son contenu fait au plus 5 Go, et au plus dix fois la taille de l'archive.
- Un en-tête YAML de plus de 64 Ko, ou qui utilise des ancres et des alias (`&nom`, `*nom`), n'est pas lu : il est gardé dans la page dans un bloc importé. Au plus 100 tags sont lus dans un en-tête.
- Le contenu que Trameo ne sait pas encore afficher est gardé dans un bloc importé, qui peut être copié, transformé en bloc de code ou supprimé.
- Les images hébergées ailleurs que dans l'export ne sont pas téléchargées. Avec la connexion Notion, les icônes des pages le sont : une image externe utilisée comme icône devient une icône image.
- Les commentaires, et les formules des bases Notion, ne sont pas importés (les formules gardent leur résultat).
- Les mentions de personnes venant de Notion, dans le texte, gardent leur nom mais ne sont reliées à aucun compte Trameo.
- Une relation Notion vers une base qui n'est pas importée garde les titres de ses pages, en texte ; une agrégation Notion que Trameo ne sait pas calculer (une fonction non proposée, ou qui lit le titre, une formule ou une autre agrégation) garde son résultat. Avec une archive d'export, relations et agrégations gardent leur texte.
- Confluence ne peut pas encore être importé.
