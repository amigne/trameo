# Leçon 4 : décrire les pages

Le voyage passe par plusieurs villes. Dans cette leçon, vous donnez des propriétés aux pages, puis créez un modèle pour la page de chaque ville.

## Ajouter des propriétés

1. Créez une sous-page d'« Itinéraire » nommée « Lisbonne ».
2. Sous le titre, cliquez sur **Ajouter une propriété**. Tapez « Nuits », choisissez le type **Nombre**, puis cliquez sur **Créer**. Inscrivez 3.
3. Ajoutez une propriété « Statut » de type **Sélection** : tapez « À réserver » et choisissez **Créer « À réserver »**.

Ces propriétés existent désormais dans l'espace : n'importe quelle page peut les porter. **Propriétés**, en bas de la barre latérale, les liste toutes.

![La page « Lisbonne » et ses propriétés](../images/properties.png)

## Créer un modèle

1. Sur « Lisbonne », ouvrez **Actions sur la page** et choisissez **Enregistrer comme modèle**. Le modèle s'ouvre.
2. Changez son titre en « Séjour du {{date}} », videz ses valeurs, et ajoutez un titre « À voir » dans son contenu.

![Un modèle, et le bouton qui crée des pages à partir de lui](../images/template-page.png)

## Utiliser le modèle

1. Sur le modèle, cliquez sur **Nouvelle page depuis ce modèle** : la nouvelle page a les propriétés, le titre « À voir », et la date du jour dans son titre. Renommez-la « Porto ».
2. Sur « Itinéraire », ouvrez **Actions sur la page** › **Ajouter une sous-page** : la nouvelle page est vide. Sous le contenu, **Partir d'un modèle :** propose votre modèle.

Ouvrez **Modèles** en bas de la barre latérale pour voir tous vos modèles.

## Pour aller plus loin

- [Propriétés](../organize/properties.md) : chaque type, les formats, les propriétés de l'espace.
- [Modèles](../templates.md) : variables, appliquer un modèle, héritage.

Leçon suivante : [Suivre avec une base de données](05-database.md).
