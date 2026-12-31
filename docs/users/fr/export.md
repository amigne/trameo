# Exporter

## Exporter une page

Dans **Actions sur la page** (« ⋯ » en haut à droite d'une page) :

- **Exporter en Markdown** ouvre la page en fichier Markdown ;
- **Exporter en HTML…** prépare des pages que tout navigateur ouvre (voir [plus bas](#exporter-en-html)) ;
- **Exporter avec les fichiers (.zip)** télécharge la page et ses fichiers joints dans un `.zip` ;
- **Exporter en PDF** télécharge un PDF de la page, produit par le serveur, quand l'administrateur l'a choisi (voir [Administration](administration.md#export-pdf)) ;
- sinon, **Exporter en PDF (impression)** ouvre la fenêtre d'impression du navigateur : choisissez « Enregistrer au format PDF » comme imprimante.

Dans les deux cas, les notes de bas de page sont imprimées en fin de page, et tous les volets des onglets sont imprimés.

![Les exports d'une page, dans les actions sur la page](images/export-page.png)

## Exporter en HTML

Un export HTML est un `.zip` de pages qui s'ouvrent dans tout navigateur, sans Trameo et sans réseau : pour remettre des notes à quelqu'un, garder une copie lisible ou les mettre sur un site web. Toute personne qui peut lire une page peut l'exporter.

1. Dans **Actions sur la page**, **Actions sur le dossier** ou **Actions sur la base**, choisissez **Exporter en HTML…**. Pour un espace entier, si vous en êtes propriétaire, cliquez sur son nom en haut de la barre latérale, puis sur **Exporter en HTML…**.
2. Pour une page qui a des sous-pages, décochez **Avec ses sous-pages** pour l'exporter seule.
3. Cliquez sur **Préparer l'export**, puis sur **Télécharger**.

![Exporter une page en HTML](images/export-html.png)

Décompressez le fichier, puis ouvrez la page. Pour un espace, partez de `index.html`, qui liste toutes les pages.

- Les liens entre les pages exportées, les fichiers joints, les notes de bas de page, les formules, les tags et les propriétés sont conservés. Un lien vers une page laissée de côté l'ouvre dans Trameo, pour les personnes qui y ont accès.
- Un dossier a une page qui liste son contenu, et une base de données une page avec le tableau de ses lignes.
- Votre prochain export d'une page remplace celui-ci : téléchargez-le d'abord.

## Exporter une base de données

**Exporter en CSV**, dans **Actions sur la base**, télécharge les lignes de la base et leurs valeurs ([Bases de données](databases.md#exporter-une-base)).

## Exporter un espace entier

Cliquez sur le nom de l'espace en haut de la barre latérale, puis sur **Exporter en Markdown…**, puis sur **Préparer l'export**. L'export se poursuit même si vous fermez la fenêtre. Quand il est prêt, cliquez sur **Télécharger**.

L'archive est un `.zip` de tout l'espace :

- les dossiers et les pages en fichiers Markdown (une page qui a des sous-pages a aussi un dossier) ;
- les fichiers joints à côté, et les couvertures choisies dans la galerie ;
- les liens entre pages conservés ;
- le titre, les tags, l'icône, les dates et les propriétés dans l'en-tête de chaque fichier.

Obsidian l'ouvre comme un coffre, et Trameo peut le réimporter ([Importer des notes](import.md#markdown)).

L'archive se télécharge pendant une durée limitée (« Disponible jusqu'au … ») ; **Exporter à nouveau** en prépare une nouvelle.

![Exporter un espace entier](images/export-workspace.png)

## Déplacer un espace vers un autre serveur Trameo

Une archive Trameo contient tout ce qu'il y a dans un espace : pages, dossiers, bases de données et leurs vues, tags, propriétés, collections, modèles, commentaires, corbeille et fichiers joints. Un autre serveur Trameo, ou le même, l'importe comme un nouvel espace, sans rien perdre.

### Exporter une archive Trameo

Cliquez sur le nom de l'espace en haut de la barre latérale, puis sur **Exporter en archive Trameo…**, puis sur **Préparer l'export**. L'export se poursuit même si vous fermez la fenêtre. Quand il est prêt, cliquez sur **Télécharger** : vous obtenez un fichier `.trameo`.

![Export d'un espace en archive Trameo](images/export-trameo.png)

### Importer une archive Trameo

Sur l'autre serveur, cliquez sur le nom de l'espace en haut de la barre latérale, puis sur **Importer un espace Trameo…**. Cliquez sur **Choisir un fichier .trameo**, choisissez le fichier, puis cliquez sur **Importer**. L'import se poursuit même si vous fermez la fenêtre.

L'archive devient un nouvel espace partagé, sous le nom qu'il avait, dont vous êtes propriétaire. **Ouvrir l'espace** l'ouvre.

![Import d'une archive Trameo comme nouvel espace](images/import-trameo.png)

Les personnes citées dans les pages (mentions, propriétés de type personne, commentaires) sont retrouvées par leur adresse e-mail. Celles qui n'ont pas de compte sur ce serveur sont listées dans le rapport, et apparaissent comme anciens membres.

## Limitations

- Seul un propriétaire de l'espace peut l'exporter en entier.
- Dans un export HTML, une base de données affichée dans une page devient un lien vers elle, le code n'est pas coloré, les diagrammes sont remplacés par leur source, et les icônes qui ne sont ni des emojis ni des images sont laissées de côté. Trameo ne peut pas importer de nouveau un export HTML.
- Dans un export Markdown, les bases de données sont exportées comme des pages avec un tableau, leurs lignes en sous-pages.
- Une archive Trameo ne reprend pas les membres de l'espace et leurs rôles : invitez-les de nouveau. Elle ne reprend pas non plus les réglages de l'assistant de l'espace ni les conversations avec l'assistant.
- Une archive faite par une version plus récente de Trameo peut être refusée par un serveur plus ancien : mettez-le d'abord à jour.
