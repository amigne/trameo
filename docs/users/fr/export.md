# Exporter

## Exporter une page

Dans **Actions sur la page** (« ⋯ » en haut à droite d'une page) :

- **Exporter en Markdown** ouvre la page en fichier Markdown ;
- **Exporter avec les fichiers (.zip)** télécharge la page et ses fichiers joints dans un `.zip` ;
- **Exporter en PDF (impression)** ouvre la fenêtre d'impression du navigateur : choisissez « Enregistrer au format PDF » comme imprimante. Les notes de bas de page sont imprimées en fin de page, et tous les volets des onglets sont imprimés.

## Exporter une base de données

**Exporter en CSV**, dans **Actions sur la base**, télécharge les lignes de la base et leurs valeurs ([Bases de données](databases.md#exporter-une-base)).

## Exporter un espace entier

Cliquez sur le nom de l'espace en haut de la barre latérale, puis sur **Exporter en Markdown…**, puis sur **Préparer l'export**. L'export se poursuit même si vous fermez la fenêtre. Quand il est prêt, cliquez sur **Télécharger**.

L'archive est un `.zip` de tout l'espace :

- les dossiers et les pages en fichiers Markdown (une page qui a des sous-pages a aussi un dossier) ;
- les fichiers joints à côté ;
- les liens entre pages conservés ;
- le titre, les tags, l'icône, les dates et les propriétés dans l'en-tête de chaque fichier.

Obsidian l'ouvre comme un coffre, et Trameo peut le réimporter ([Importer des notes](import.md#markdown)).

L'archive se télécharge pendant une durée limitée (« Disponible jusqu'au … ») ; **Exporter à nouveau** en prépare une nouvelle.

## Limitations

- Seul un propriétaire de l'espace peut l'exporter en entier.
- Les bases de données sont exportées comme des pages avec un tableau, leurs lignes en sous-pages.
