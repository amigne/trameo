# Modèles

Un modèle est une page dont d'autres pages partent. Une page créée depuis un modèle reçoit une copie de son contenu, de ses propriétés (dans le même ordre), de ses tags, de son icône et de sa couverture ; modifier le modèle ensuite ne change pas les pages déjà créées.

## Créer un modèle

- Cliquez sur **Modèles** en bas de la barre latérale, puis sur **Nouveau modèle**.
- Ou, depuis une page existante, choisissez **Enregistrer comme modèle** dans **Actions sur la page** : un modèle est créé depuis la page, qui reste telle quelle.

Un modèle se modifie comme n'importe quelle page. Un bandeau en haut indique « Modèle : les pages créées depuis lui en reçoivent une copie. »

![Un modèle et son bandeau](images/template-page.png)

## Créer une page depuis un modèle

- Sur le modèle, cliquez sur **Nouvelle page depuis ce modèle** (dans le bandeau ou dans **Actions sur la page**).
- Sur une page vide, sous le contenu, **Partir d'un modèle :** propose les premiers modèles ; **Tous les modèles…** les affiche tous.
- Dans un dossier dont le **Modèle des nouvelles pages** est réglé, chaque nouvelle page part de lui ([Dossiers](organize/folders.md#modèle-des-nouvelles-pages)). Sur le dossier **Journal**, chaque nouveau jour reçoit ainsi sa mise en page ([Journal](organize/journal.md#un-modèle-pour-chaque-jour)).

### Largeur des pages

Sur un modèle, **Largeur de la page** dans **Actions sur la page** donne aussi la largeur des pages créées depuis lui. Avec **Largeur par défaut**, le modèle s'en remet aux réglages de l'espace et de votre compte ([Largeur de la page](pages.md#largeur-de-la-page)).

## Appliquer un modèle à une page

Dans **Actions sur la page** d'une page, choisissez **Appliquer un modèle…**, puis le modèle. Les propriétés du modèle qui manquent à la page sont ajoutées ; celles de la page gardent leur valeur et leur place. Si la page a déjà du contenu, choisissez ce qu'il devient :

- **Ajouter le contenu du modèle à la fin** ;
- **Remplacer le contenu de la page** ;
- **Garder le contenu de la page (propriétés seulement)**.

![Appliquer un modèle à une page](images/apply-template.png)

## Insérer un modèle dans une page

Dans le menu « / », les modèles de l'espace sont proposés après les blocs : en choisir un insère son contenu à l'endroit du curseur.

## Variables

Ces variables sont remplacées quand une page est créée depuis le modèle, dans son contenu et dans son titre :

| Variable     | Remplacée par                |
| ------------ | ---------------------------- |
| `{{date}}`   | Le jour                      |
| `{{time}}`   | L'heure                      |
| `{{title}}`  | Le titre de la nouvelle page |
| `{{author}}` | Votre nom                    |

Un modèle intitulé « Réunion du {{date}} » crée des pages intitulées avec le jour. Les variables gardent leur nom anglais quelle que soit la langue de l'interface.

## Un modèle bâti sur un autre

Sur un modèle, **Hérite du modèle** choisit un modèle parent. Le modèle reprend alors les propriétés de son parent. Pour reprendre aussi son contenu, écrivez `{{PARENT}}` seul sur une ligne : il est remplacé par le contenu du parent quand une page est créée.

Un modèle de ligne d'une base peut aussi hériter, d'un modèle de l'espace ou d'un autre modèle de ligne de la même base. Une nouvelle ligne reprend alors le contenu du parent à la place de `{{PARENT}}`, son icône, sa couverture et ses tags, et les valeurs de ses propriétés nommées comme une colonne du même type. Les valeurs propres au modèle de ligne l'emportent. Une modification du parent se voit dans la nouvelle ligne suivante, et dans le [Contenu du modèle dans les lignes](databases.md#contenu-du-modèle-dans-les-lignes), dont les variables `{{prop:Colonne}}` sont aussi remplies dans le contenu du parent.

![Un modèle de ligne qui hérite d'un modèle de l'espace](images/row-template-parent.png)

## Modèles de lignes de base de données

Une base de données peut avoir ses propres modèles pour les nouvelles lignes ; voir [Bases de données](databases.md#modèles-de-lignes). Sous **Modèles**, la section **Modèles de ligne** les liste par base, avec des boutons pour modifier, renommer, dupliquer ou supprimer chacun.

![Les modèles de ligne sur la page Modèles](images/templates-row-templates.png) L'un d'eux peut s'afficher dans chaque ligne, rempli avec ses valeurs : voir [Contenu du modèle dans les lignes](databases.md#contenu-du-modèle-dans-les-lignes).

## Limitations

- Une page créée depuis un modèle ne suit pas les modifications ultérieures du modèle.
- Les modèles n'apparaissent pas dans l'arbre des pages : ils sont listés sous **Modèles**.
