# Leçon 5 : suivre avec une base de données

Activités, réservations, coûts : dans cette leçon, vous les suivez dans une base de données et les regardez de plusieurs façons.

## Créer la base

1. Dans l'arbre, ouvrez le menu du dossier « Voyages » et choisissez **Ajouter une base de données**. Nommez-la « Activités ».
2. Cliquez sur **Nouvelle ligne** et tapez « Tram 28 » ; ajoutez deux autres lignes : « Océanarium » et « Soirée fado ».

Chaque ligne est une page : **Ouvrir** à côté d'une ligne l'ouvre, pour y écrire des notes.

## Ajouter des colonnes

1. Cliquez sur **Ajouter une colonne** au bout de l'en-tête. Choisissez la propriété existante « Statut ».
2. Ajoutez une colonne « Jour » de type **Date**, et une colonne « Coût » de type **Nombre**. Dans le menu de « Coût », choisissez le format **Euro (€)**.
3. Remplissez les cellules de chaque ligne.

![La base « Activités » en tableau](../images/database-table.png)

## La regarder autrement

1. Cliquez sur **Ajouter une vue** (« + » à côté des onglets) et choisissez **Kanban**. Les lignes sont regroupées par « Statut » : faites glisser une carte dans un autre couloir pour changer son statut.
2. Ajoutez une vue **Calendrier** : les lignes sont placées sur leur jour. Faites-en glisser une sur un autre jour pour changer sa date.
3. De retour sur le tableau, utilisez **Filtrer** › **Ajouter un filtre** pour n'afficher que ce qui coûte plus de 10, et **Trier** pour classer les lignes par jour.

![La même base en kanban](../images/database-kanban.png)

## L'afficher dans une page

Sur « Voyage à Lisbonne », tapez `/linked-database` et choisissez « Activités » : la base s'affiche dans la page, avec ses vues.

## Pour aller plus loin

- [Bases de données](../databases.md) : colonnes, vues, modèles de lignes, entrée et sortie des pages, export CSV.

Leçon suivante : [Retrouver](06-find.md).
