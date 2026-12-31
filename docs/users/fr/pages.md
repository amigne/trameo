# Pages

Tout ce que vous écrivez dans Trameo se trouve dans des pages. Une page peut contenir d'autres pages, ses sous-pages, et toutes apparaissent dans l'arbre de la barre latérale.

## Créer une page

- En bas de l'arbre, cliquez sur **Nouvelle page** : la page est créée à la racine de l'espace.
- Pour créer une sous-page, survolez une page dans l'arbre et cliquez sur son bouton « + », ou choisissez **Ajouter une sous-page** dans **Actions sur la page** (« ⋯ » en haut à droite de la page).
- Dans un dossier, utilisez **Nouvelle page dans ce dossier**.

Une nouvelle page s'ouvre avec son titre sélectionné : saisissez-le, puis appuyez sur <kbd>Entrée</kbd> (ou la flèche vers le bas) pour passer au contenu. Une page sans titre affiche **Sans titre**.

## Titre, icône et couverture

### Icône

Survolez le titre et cliquez sur **Ajouter une icône**, ou cliquez sur l'icône actuelle pour la changer. Le sélecteur a trois onglets :

- **Émojis** : cherchez un émoji par son nom, dans la langue de l'interface ; les plus récents viennent en premier. Le bouton **Couleur de peau** choisit le ton des émojis qui en ont un.
- **Icônes** : cherchez une icône par son nom anglais, et choisissez sa couleur avec **Couleur de l'icône**.
- **Image** : **Envoyer une image**, ou collez-la ou déposez-la sur l'onglet. Elle est recadrée en carré ; une image SVG est redessinée nette. **Images de l'espace** propose à nouveau les images que d'autres pages ont déjà comme icône.

**Retirer** enlève l'icône.

![Le sélecteur d'icône](images/icon-picker.png)

### Couverture

Survolez le titre et cliquez sur **Ajouter une couverture**. Dans l'onglet **Galerie**, cliquez sur :

- une couleur ou un dégradé, ou l'une des **Photos** fournies avec Trameo (survolez une photo pour voir son auteur) ;
- ou l'une des **Images de cet espace** : les images que ses pages affichent déjà, les plus récentes d'abord. **Rechercher dans les images** en trouve une par son nom. L'image est reprise telle quelle, sans être envoyée à nouveau.

![La galerie de couvertures](images/cover-gallery.png)

Dans l'onglet **Envoyer** :

- **Envoyer une image** depuis votre appareil, ou collez ou déposez une image dans la fenêtre (largeur conseillée : au moins 1500 pixels) ;
- ou saisissez l'adresse d'une image sur le web (elle doit commencer par `https://`) et cliquez sur **Valider**.

Quand l'assistant IA peut générer des images pour vous dans cet espace, l'onglet **Générer avec l'IA** dessine une couverture à partir d'une description. Décrivez seulement l'image, pas son format : Trameo demande une bannière large, sans texte, avec le sujet au milieu. Cliquez sur **Générer** ; l'image s'affiche recadrée comme le sera la couverture. **Utiliser comme couverture** la met sur la page, **Réessayer** en dessine une autre, et **Modifier la description** revient à la description. Rien ne change sur la page avant que vous cliquiez sur **Utiliser comme couverture**. Voir [Générer une image](ai-assistant.md#générer-une-image).

![Une couverture générée par l'assistant](images/cover-ai.png)

Survolez la couverture pour la modifier :

- **Changer la couverture** choisit une autre image ;
- **Repositionner** : faites glisser l'image, ou utilisez **Monter l'image** et **Descendre l'image**, puis **Enregistrer la position** (ou **Annuler**) ;
- **Retirer la couverture** l'enlève.

### Description

Sous le titre, cliquez sur **Ajouter une description…** pour écrire un court résumé de la page.

### Alias

Les alias sont d'autres noms de la page : la recherche la trouve par eux, et ils sont proposés quand vous liez une page avec `[[`. Pour en ajouter un, choisissez **Ajouter un alias** dans **Actions sur la page**, saisissez le nom et appuyez sur <kbd>Entrée</kbd>. Pour retirer un alias, cliquez sur la croix à côté.

## Largeur de la page

Dans **Actions sur la page**, **Largeur de la page** règle la largeur du contenu : **Étroite**, **Large** ou **Pleine largeur**.

![La largeur de la page, dans les actions sur la page](images/page-width.png)

Une nouvelle page prend sa largeur à sa création, du premier de ces réglages qui en donne une :

1. son [modèle](templates.md#largeur-des-pages) ;
2. pour une page du [journal](organize/journal.md), du [scratchpad](organize/scratchpad.md) ou de la [liste « À lire »](organize/reading-list.md), la largeur que vous avez choisie dans **Mon compte** ([Langue, région et formats](getting-started.md#langue-région-et-formats)) ;
3. la **Largeur des pages par défaut** de l'espace ([Espaces et partage](workspaces-and-sharing.md)) : **Étroite**, sauf si un propriétaire l'a changée.

Changer un de ces réglages ensuite ne change pas les pages déjà créées. Une page garde sa largeur quand vous la déplacez, y compris vers un autre espace.

## Verrouiller une page

Le cadenas en haut à droite de la page la verrouille et la déverrouille en un clic : ouvert quand la page peut être modifiée, fermé quand elle est verrouillée. **Verrouiller la page** dans **Actions sur la page** fait la même chose.

Une page verrouillée est protégée des modifications accidentelles : y taper ne change rien, et le cadenas fermé s'éclaire un instant. Cliquez sur le cadenas fermé, ou sur **Déverrouiller la page** dans **Actions sur la page**, pour la modifier de nouveau. Une page verrouillée peut toujours être déplacée ou renommée dans l'arbre.

Les membres qui ne peuvent pas modifier la page voient un cadenas fermé quand elle est verrouillée, sans pouvoir la déverrouiller.

![Une page verrouillée, avec le cadenas fermé en haut à droite](images/locked-page.png)

## Dates de relecture

Pour revérifier une page plus tard, choisissez **Définir une date de relecture…** dans **Actions sur la page**. Choisissez le jour dans **À relire le**, la fréquence ensuite dans **Alors** (**Une seule fois**, **Chaque semaine**, **Chaque mois**, **Tous les 3 mois**, **Tous les 6 mois** ou **Chaque année**), et le membre qui reçoit le rappel dans **Relecteur**, puis **Enregistrer**.

![Définir la date de relecture d'une page](images/review-date.png)

À partir de ce jour, la page indique qu'elle était à relire. **Marquer comme relue** avance la date de relecture de l'intervalle choisi, ou la retire après une relecture faite **Une seule fois**.

![Une page à relire](images/review-due.png)

Le jour de la relecture, le relecteur reçoit une [notification](notifications.md) sur la ligne **Relectures à faire** de **Ce que vous recevez**.

**Pages à relire**, dans le menu de l'espace de travail (son nom en haut de la barre latérale), liste les pages qui ont une date de relecture, la plus proche d'abord ; celles à relire sont signalées. **Retirer la date de relecture** dans la fenêtre de la date de relecture la retire.

## Copier le lien d'une page

Pour envoyer une page à un autre membre de l'espace, choisissez **Copier le lien** dans **Actions sur la page**, ou dans le menu de la page dans l'arbre. Le message « Lien copié » le confirme : collez le lien dans un message ou une autre application. Les dossiers et les bases de données ont aussi **Copier le lien**, dans leur menu d'actions.

Le lien reste valable si la page est renommée ou déplacée. En l'ouvrant, seuls les membres de son espace voient la page.

Quand vous collez le lien d'une page ou d'un bloc dans une page que vous modifiez, il devient un lien de page qui affiche le titre actuel de la cible. Collé sur des mots sélectionnés, il fait de ces mots le lien. Dans du code, il reste du texte. Un lien, dans une page, qui pointe vers une autre page de l'espace ouvre cette page dans Trameo, dans le même onglet ; maintenez <kbd>Ctrl</kbd> (<kbd>⌘</kbd> sur un Mac) ou utilisez le bouton du milieu de la souris pour l'ouvrir dans un nouvel onglet.

![Le menu d'une page dans l'arbre, sur Copier le lien](images/copy-link.png)

### Copier le lien d'un bloc

Pour désigner un endroit précis d'une page (un paragraphe, un élément de liste, une image, un tableau…), sélectionnez le bloc avec sa poignée « ⋮⋮ », puis cliquez sur **Copier le lien du bloc** dans la barre qui apparaît au-dessus. Le message « Lien copié » le confirme.

En ouvrant le lien, la page s'affiche, défile jusqu'au bloc et le met brièvement en évidence. Le lien reste valable si le bloc est modifié ou déplacé dans la page, et si un titre est renommé. Si le bloc a été supprimé, la page s'ouvre en haut avec le message « Le bloc visé par le lien n'est plus dans cette page. »

Copier le lien d'un bloc est proposé sur les pages que vous pouvez modifier.

![Un bloc sélectionné avec sa poignée, sur Copier le lien du bloc](images/copy-block-link.png)

## Pages liées

Cliquez sur le bouton des liens, en haut à droite d'une page, pour ouvrir **Pages liées** à côté :

- **Liée depuis** : les pages qui lient vers cette page, avec le texte autour de chaque lien ;
- **Lie à** : les pages vers lesquelles cette page fait un lien.

Un lien vers un bloc ou un titre de la page compte comme un lien vers la page. Un lien écrit dans un [bloc synchronisé](blocks.md#blocs-synchronisés) compte pour chaque page qui affiche le bloc, marqué « dans un bloc synchronisé ». Les pages d'une colonne relation comptent aussi, marquées « relation » : décochez **Inclure les colonnes relation** pour les écarter. Cliquez sur une page pour l'ouvrir. Les pages dans la corbeille, et celles que vous ne pouvez pas lire, ne sont pas listées. Hors ligne, le panneau affiche les dernières listes reçues.

![Les pages liées d'une page](images/linked-pages.png)

## Graphe des pages

**Graphe**, dans la barre latérale, dessine les pages et les bases de données de l'espace comme des points, et les liens entre elles comme des traits. Plus une page a de liens, plus son point est gros. Pointez une page pour éclairer ses voisines ; cliquez dessus pour l'ouvrir. Faites glisser une page pour la déplacer, le fond pour vous déplacer, et zoomez avec la molette ou les boutons en bas à droite.

- **Dossier** et **Tag** ne gardent que les pages d'un dossier, ou qui portent un tag.
- **Inclure les colonnes relation** ajoute les liens faits par les colonnes relation.
- **Afficher les pages sans lien** ajoute les pages qui ne lient à aucune page et vers lesquelles aucune page ne lie.

Pour voir le voisinage d'une page, choisissez **Afficher dans le graphe** dans son menu : le graphe est centré sur elle, avec les pages qui lui sont liées jusqu'à la **Profondeur** choisie (1 à 3). **Afficher tout l'espace** revient à toutes les pages. Hors ligne, le graphe utilise les derniers liens reçus.

Le graphe affiche au plus 2 000 pages : au-delà, seulement les plus liées, comme l'indique le compteur en haut à droite. **Dossier**, **Tag** ou **Afficher dans le graphe** permettent de voir les autres.

![Le graphe des pages d'un espace](images/graph.png)

## Dupliquer une page

Choisissez **Dupliquer** dans **Actions sur la page**, ou dans le menu de la page dans l'arbre. La copie, intitulée « <titre> (copie) », se place juste après l'original et s'ouvre. Elle a le même contenu, la même icône, la même couverture, la même description, les mêmes propriétés et les mêmes tags. **Dupliquer avec les sous-pages**, proposé quand la page en a, copie aussi ses sous-pages, à tous les niveaux, avec les bases de données qui s'y trouvent et leurs lignes.

Dans la copie :

- les fichiers joints et les images sont les mêmes que dans l'original ;
- un bloc synchronisé reste synchronisé avec l'original ;
- avec les sous-pages, un lien vers une des sous-pages copiées, ou une base affichée dans la page, mène à sa copie.

Une ligne de base de données se duplique de la même façon, depuis sa page : la copie va dans la même base, avec les mêmes valeurs.

![Le menu d'une page dans l'arbre, sur Dupliquer avec les sous-pages](images/duplicate.png)

## L'arbre des pages

### Ouvrir et replier

Cliquez sur une page pour l'ouvrir. La flèche à gauche d'une page qui a des sous-pages les replie ou les déplie. La page ouverte est toujours visible : ses parents sont dépliés.

Au clavier, une fois qu'une page de l'arbre a le focus :

| Touches                                                    | Action                              |
| ---------------------------------------------------------- | ----------------------------------- |
| <kbd>↑</kbd> <kbd>↓</kbd>, <kbd>Début</kbd> <kbd>Fin</kbd> | Passer d'une page à l'autre         |
| <kbd>→</kbd> <kbd>←</kbd>                                  | Déplier ou replier, aller au parent |
| <kbd>Entrée</kbd> ou <kbd>Espace</kbd>                     | Ouvrir la page                      |
| <kbd>F2</kbd>                                              | Renommer                            |

### Le menu d'une page dans l'arbre

Survolez une page et cliquez sur son bouton « ⋯ », ou faites un clic droit sur la page. Au clavier, utilisez la touche <kbd>Menu</kbd> ou <kbd>Maj</kbd> + <kbd>F10</kbd>. Le menu propose :

- **Ajouter une sous-page**, **Ajouter un sous-dossier**, **Ajouter une base de données** ;
- **Renommer** (ou double-cliquez sur la page, ou appuyez sur <kbd>F2</kbd>), puis <kbd>Entrée</kbd> pour valider ou <kbd>Échap</kbd> pour annuler ;
- **Ajouter une icône…** ou **Changer l'icône…** ;
- **Tags…** ;
- **Copier le lien**, **Ouvrir dans un nouvel onglet** ;
- **Dupliquer**, et **Dupliquer avec les sous-pages** (pour une base, **Dupliquer sans les lignes** et **Dupliquer avec les lignes**) ;
- **Mettre à la corbeille**.

Si votre rôle ne permet que la lecture, le menu ne propose que **Copier le lien** et **Ouvrir dans un nouvel onglet**.

![Le menu d'une page dans l'arbre](images/tree-menu.png)

### Déplacer des pages

- Faites glisser une page dans l'arbre. Déposée sur le bord haut ou bas d'une autre page, elle se place avant ou après celle-ci ; déposée au milieu, elle devient sa sous-page.
- Ou choisissez **Déplacer vers…** dans **Actions sur la page** : cherchez la page, le dossier ou la base de destination, ou choisissez **Racine de l'espace**.

Une page se déplace avec ses sous-pages.

### Déplacer ou copier vers un autre espace

Dans **Déplacer vers…**, choisissez dans la liste du haut un autre espace où vous pouvez écrire, puis la page ou le dossier de destination, ou **Racine de l'espace**. Une confirmation indique ce qui suit, puis :

- **Déplacer** emmène la page et ses sous-pages dans l'autre espace et les supprime de celui-ci. Les liens des pages restées ici pointent vers les nouvelles pages.
- **Copier** y place une copie et garde l'original ici.

![Déplacer une page vers un autre espace](images/move-to-workspace.png)

Ce qui suit : le contenu, le titre, l'icône, la couverture, les propriétés, les tags, les fichiers joints et les lignes d'une base ; lors d'un déplacement, aussi les commentaires, le verrou et la date de révision. Les propriétés et les tags sont associés par leur nom dans l'autre espace, et y sont créés s'ils manquent. Dans l'autre espace, les pages prennent le jour du déplacement comme date de création.

Ce qui ne suit pas : l'historique, les abonnés et les automations liées aux pages. Les lignes d'une base qui sont à la corbeille restent dans la corbeille d'ici, avec leurs valeurs. Les blocs synchronisés sont copiés : ils ne sont plus synchronisés avec les pages restées dans cet espace.

Limites :

- il faut être en ligne ;
- déplacer demande le droit de supprimer les pages ici, et déplacer comme copier demandent le droit d'écrire dans l'autre espace ;
- une base de l'autre espace ne peut pas être la destination ;
- 2000 pages au plus à la fois.

### Sélectionner plusieurs pages

Maintenez <kbd>Ctrl</kbd> (<kbd>⌘</kbd> sur Mac) et cliquez sur des pages pour les ajouter à la sélection, ou maintenez <kbd>Maj</kbd> pour sélectionner une plage. Une barre indique combien de pages sont sélectionnées :

- **Déplacer…** les déplace toutes vers la même destination ;
- **Corbeille** les met toutes à la corbeille ;
- **Annuler la sélection** (ou <kbd>Échap</kbd>) vide la sélection.

Vous pouvez aussi faire glisser une sélection dans l'arbre.

![Deux pages sélectionnées, et la barre de la sélection](images/select-pages.png)

## Faire le ménage dans l'espace

Dans le menu de l'espace, choisissez **Faire le ménage dans l'espace…**. Il liste :

- les **Doublons possibles** : des pages de même titre (sans tenir compte des majuscules ni des espaces). Choisissez la page à garder, puis **Fusionner dans la page gardée** : le contenu des autres est ajouté à sa fin, leurs liens, relations et sous-pages mènent à elle, et elles vont à la corbeille. **Pas des doublons** masque le groupe ;
- les **Liens morts** : des liens vers une page supprimée, ou dans la corbeille. **Ouvrir** mène à la page qui contient le lien ; pour une page dans la corbeille, **Restaurer la page** la fait revenir ;
- les **Pages orphelines** : des pages à la racine, sans sous-pages, vers lesquelles aucune page ne pointe. **Mettre à la corbeille** en retire une.

![Faire le ménage dans l'espace](images/cleanup.png)

Cliquer sur une page l'ouvre. **Ignorer** masque un élément pour tous les membres ; **Afficher à nouveau les éléments ignorés** les liste tous de nouveau. Les modèles, les lignes des bases de données et les notes du scratchpad sont laissés de côté. Les éditeurs et les propriétaires peuvent faire le ménage dans un espace.

## La corbeille

**Mettre à la corbeille** (dans **Actions sur la page** ou dans le menu de l'arbre) supprime une page avec ses sous-pages. Une page à la corbeille peut encore être ouverte : un bandeau le signale et propose **Restaurer** et **Supprimer définitivement**.

Ouvrez **Corbeille** en bas de la barre latérale pour voir tous les éléments supprimés :

- **Restaurer** remet l'élément à sa place ;
- **Supprimer définitivement** l'efface, après confirmation ;
- **Vider la corbeille** efface tous les éléments, après confirmation.

![La corbeille](images/trash.png)

### Éléments vides

Un élément vide est supprimé définitivement au lieu d'aller à la corbeille :

- une page sans titre et sans rien dedans : ni contenu, ni icône, ni couverture, ni tags, ni valeurs de propriétés, ni commentaires, ni sous-pages ;
- un dossier qui ne contient rien, quel que soit son titre, sans icône ni **Modèle des nouvelles pages** ;
- une base sans titre, sans ligne, et sans colonne ni vue ajoutée.

Un message confirme la suppression, avec **Annuler** pendant 15 secondes ; l'élément est effacé quand le message disparaît. Quand plusieurs éléments sont supprimés ensemble, chaque élément vide est effacé et les autres vont à la corbeille.

![Le message d’un élément supprimé définitivement, avec Annuler](images/deleted-for-good.png)

Un élément vide est effacé même quand Trameo est fermé ou rechargé avant la disparition du message : au prochain démarrage, ou par un autre appareil d'un membre qui peut modifier l'espace. Supprimé hors ligne, il est effacé quand Trameo retrouve la connexion, s'il est toujours vide ; un élément qui s'avère avoir du contenu reste dans la corbeille. Un élément restauré depuis la corbeille, ou modifié entre-temps, n'est jamais effacé. Tant qu'il n'est pas effacé, un élément vide n'apparaît pas dans la corbeille.

## Exporter et imprimer une page

**Actions sur la page** propose aussi **Exporter en Markdown**, **Exporter avec les fichiers (.zip)** et **Exporter en PDF** (ou **Exporter en PDF (impression)**). Ces commandes sont décrites dans [Exporter](export.md#exporter-une-page).

## Limitations

- Un élément supprimé définitivement ne peut pas être récupéré.
- Une page dupliquée ne garde pas la date de relecture de l'originale.
- Les dossiers ne peuvent pas être dupliqués.
- Sans connexion réseau, une copie ne reçoit que le contenu des pages déjà ouvertes sur cet appareil ; un message signale quand une partie du contenu n'a pas pu être copiée.
- Si votre rôle dans un espace ne permet que la lecture, les pages sont en lecture seule : le message « Lecture seule : votre rôle dans cet espace ne permet pas de modifier les pages. » s'affiche, et l'arbre ne peut pas être modifié. Les commentateurs voient aussi les pages en lecture seule, et peuvent les [commenter](comments.md).
- Les icônes se cherchent par leur nom anglais, quelle que soit la langue de l'interface.
- Une icône image ne bouge pas : une image animée garde sa première image.
- Une couverture donnée par adresse doit être une image PNG, JPEG, GIF, WebP ou AVIF de 10 Mo au plus ; sinon, « Image de couverture indisponible » s'affiche. Elle ne s'affiche que connecté au serveur.
