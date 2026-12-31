# Propriétés

Les propriétés sont des champs que vous remplissez sur une page : un statut, une échéance, un montant, une personne… Elles s'affichent sous le titre, dans la section **Propriétés**. Une propriété appartient à l'espace : une fois créée, elle peut être ajoutée à n'importe quelle page, et ses valeurs peuvent s'afficher en colonnes, être filtrées et triées.

![Une page avec ses tags et quatre propriétés](../images/properties.png)

## Ajouter une propriété à une page

Cliquez sur **Ajouter une propriété** sous le titre. Ensuite :

- choisissez une propriété qui existe déjà dans l'espace (les plus utilisées viennent en premier) ;
- ou saisissez un nouveau nom (**Nom de la propriété…**), choisissez son **Type**, et cliquez sur **Créer**.

## Afficher et masquer les propriétés

Au départ, les propriétés d'une page sont masquées : un bouton sous le titre indique combien la page en a, par exemple **4 propriétés**. Cliquez dessus pour les afficher ; **Masquer les propriétés** les masque de nouveau.

![Les propriétés d'une page, masquées derrière leur bouton](../images/properties-hidden.png)

Votre choix vaut pour toutes les pages, et il est gardé dans votre compte, sur tous vos appareils.

Chaque page n'affiche que les propriétés qu'elle porte, même vides. **Masquer les propriétés vides** masque les propriétés vides sur cette page.

## Remplir les propriétés au clavier

<kbd>Tab</kbd> passe à la propriété suivante et <kbd>Maj</kbd> + <kbd>Tab</kbd> à la précédente, y compris depuis une liste ouverte d'options, de personnes ou de dates : la liste se ferme et la propriété suivante prend le focus. Dans une liste ouverte, <kbd>↓</kbd> et <kbd>↑</kbd> passent d'un choix à l'autre, <kbd>Entrée</kbd> ou <kbd>Espace</kbd> en choisit un, et <kbd>Échap</kbd> ferme la liste.

## Types de propriétés

| Type                                           | Valeur                                                                                                                                                   |
| ---------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Texte**                                      | N'importe quel texte.                                                                                                                                    |
| **Nombre**                                     | Un nombre, affiché dans le format choisi (voir plus bas).                                                                                                |
| **Case à cocher**                              | Cochée ou non.                                                                                                                                           |
| **Date**                                       | Un jour, avec une **Heure** et une **Date de fin** si besoin. **Aujourd'hui** inscrit le jour même, **Effacer** vide la date.                            |
| **Sélection**                                  | Une option d'une liste.                                                                                                                                  |
| **Sélection multiple**                         | Plusieurs options d'une liste.                                                                                                                           |
| **Lien (URL)**                                 | Une adresse web ; **Ouvrir le lien** l'ouvre. Seules les adresses web, de courriel et de téléphone s'ouvrent ; toute autre valeur reste du texte simple. |
| **Courriel**                                   | Une adresse e-mail.                                                                                                                                      |
| **Personne**                                   | Un ou plusieurs membres de l'espace.                                                                                                                     |
| **Relation**                                   | Une ou plusieurs pages de l'espace, ou lignes d'une base de données.                                                                                     |
| **Fichiers**                                   | Des fichiers joints.                                                                                                                                     |
| **Date de création**, **Date de modification** | Quand la page a été créée et modifiée pour la dernière fois.                                                                                             |
| **Créé par**, **Modifié par**                  | Qui a créé la page et qui l'a modifiée en dernier.                                                                                                       |
| **Formule**                                    | Calculée à partir des autres propriétés de la page ([Colonnes formule](../databases.md#colonnes-formule)).                                               |

Une date se choisit dans le calendrier ou se tape : une date tapée est gardée quand vous appuyez sur Entrée ou quittez le champ.

Les quatre derniers types sont **Renseignée automatiquement** : ils ne se modifient pas.

### Options d'une sélection

![Les options d'une sélection, avec les pages qui les utilisent, l'une ouverte pour la renommer](../images/select-options.png)

Cliquez sur la valeur, puis tapez pour chercher parmi les options. Cliquez sur une option, ou appuyez sur <kbd>Entrée</kbd> pour la première, pour l'ajouter ou la retirer. **Créer « … »** ajoute une nouvelle option. Le champ de recherche se vide ensuite : vous pouvez taper l'option suivante aussitôt. Les options sont classées par ordre alphabétique, chacune avec le nombre de pages qui l'utilisent. La flèche à côté d'une option ouvre son éditeur :

- **Nom de l'option** : tapez le nouveau nom, puis appuyez sur <kbd>Entrée</kbd> ou quittez le champ ; <kbd>Échap</kbd> annule. Le nouveau nom s'affiche sur toutes les pages et dans toutes les vues. Deux options d'une propriété ne peuvent pas avoir le même nom.
- La couleur de l'option.
- La corbeille supprime l'option de toutes les pages.

### Pages d'une relation

![Une propriété relation qui lie une page à une autre](../images/relation-property.png)

Cliquez sur la valeur, puis tapez pour chercher les pages ; cliquez sur une page pour l'ajouter ou la retirer. Une page liée s'affiche par son titre : cliquez dessus pour ouvrir la page. Une page supprimée depuis n'est plus affichée.

Dans le menu de la propriété, **Lie à** choisit les pages proposées : **N'importe quelle page** de l'espace, ou les lignes d'une base de données. **Une seule page** n'en garde qu'une. Une base peut ne proposer qu'une partie de ses lignes aux relations vers **N'importe quelle page** ([Lignes proposées dans les liens](../databases.md#lignes-proposées-dans-les-liens)).

Quand la propriété lie à une base de données, **Filtrer les lignes proposées…**, dans son menu, limite le choix aux lignes qui remplissent des conditions sur les colonnes de cette base : les clients actifs seulement, par exemple. Le nombre de filtres est indiqué à côté.

![Le filtre des lignes proposées par une relation](../images/relation-filter.png)

Le filtre est enregistré avec la propriété, pour tout le monde. Il ne limite que ce qui peut être choisi : une page déjà choisie reste, même si elle ne remplit plus le filtre, et peut être retirée. La liste indique qu'un filtre limite les lignes proposées. Choisir une autre base dans **Lie à** retire le filtre.

### Format d'un nombre

Dans le menu d'une propriété nombre, **Format : Nombre** (il affiche le format actuel) propose : **Nombre**, **Nombre avec séparateur de milliers**, **Pourcentage**, ou une devise (**Euro (€)**, **Dollar américain ($)**, **Livre sterling (£)**, **Franc suisse (CHF)**, **Yen (¥)** et d'autres). Les nombres se saisissent et s'affichent avec votre propre séparateur décimal.

## Le menu d'une propriété

Cliquez sur le nom d'une propriété sur une page :

- **Renommer** (sur toutes les pages) ;
- **Une seule personne**, pour une propriété personne ;
- **Une seule page**, **Lie à** et **Filtrer les lignes proposées…**, pour une propriété relation (voir plus bas) ;
- **Format : Nombre** (ou le format actuel), pour une propriété nombre ;
- **Monter** et **Descendre** changent sa place dans cette page (voir plus bas) ;
- **Retirer de cette page** : la propriété reste dans l'espace ;
- **Supprimer la propriété…**, puis **Supprimer de toutes les pages** : la propriété et toutes ses valeurs sont effacées.

## L'ordre des propriétés dans une page

Une page affiche ses propriétés dans l'ordre de l'espace ou, pour une ligne d'une base de données, dans l'ordre des colonnes. Pour donner son propre ordre à une page, faites glisser une propriété par la poignée qui apparaît à gauche de son nom, à la souris ou au doigt, ou choisissez **Monter** ou **Descendre** dans son menu. Seule cette page change, pour tous les membres.

- Une propriété ajoutée ensuite se place à la fin.
- Une page créée depuis un modèle prend l'ordre du modèle ([Modèles](../templates.md)).
- **Reprendre l'ordre de l'espace**, dans le menu d'une propriété (**Reprendre l'ordre des colonnes** dans une ligne), revient à l'ordre commun.

![Une propriété glissée à une autre place dans sa page](../images/properties-page-order.png)

## Toutes les propriétés de l'espace

Cliquez sur **Propriétés** en bas de la barre latérale pour voir toutes les **Propriétés de l'espace**, avec le nombre de pages qui utilisent chacune. Elles sont listées dans l'**ordre des pages**, celui dans lequel les pages affichent leurs propriétés ; **Trier par** peut aussi les classer par **nom** ou par **utilisation**. Cliquez sur une propriété pour voir les pages qui la portent. Son menu « ⋯ » propose :

- **Renommer** ;
- **Fusionner dans « … »** une autre propriété : ses valeurs passent dans l'autre ; une page qui a déjà une valeur la garde ;
- **Supprimer**, avec toutes ses valeurs.

Dans l'**ordre des pages**, un éditeur change l'ordre des propriétés sur toutes les pages qui n'ont pas [le leur](#lordre-des-propriétés-dans-une-page) : faites glisser une propriété par sa poignée, à gauche de son nom, à la souris ou au doigt (tenue près du haut ou du bas de la page, elle fait défiler la liste), ou choisissez **Monter** ou **Descendre** dans son menu « ⋯ ». Le nouvel ordre s'affiche aussitôt, pour tous les membres.

![Les propriétés de l'espace dans l'ordre des pages, l'une en cours de déplacement](../images/properties-order.png)

## Filtres

Les dossiers, les collections et les vues des bases de données peuvent n'afficher que les éléments qui remplissent des conditions. Chaque condition porte sur une propriété, le titre, les tags ou la date de création :

| Type                               | Conditions                                                                                  |
| ---------------------------------- | ------------------------------------------------------------------------------------------- |
| Texte, lien, courriel              | **contient**, **ne contient pas**, **est**, **n'est pas**, **est vide**, **n'est pas vide** |
| Nombre                             | **est**, **n'est pas**, >, <, ≥, ≤, **est vide**, **n'est pas vide**                        |
| Date                               | **est**, **avant le**, **après le**, **est vide**, **n'est pas vide**                       |
| Sélection                          | **est**, **n'est pas**, **est vide**, **n'est pas vide**                                    |
| Sélection multiple, personne, tags | **contient**, **ne contient pas**, **est vide**, **n'est pas vide**                         |
| Case à cocher                      | **est cochée**, **n'est pas cochée**                                                        |
| Fichiers                           | **est vide**, **n'est pas vide**                                                            |

## Limitations

- Deux propriétés ne peuvent pas porter le même nom.
- Le type d'une propriété se choisit à sa création.
