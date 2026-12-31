# Espaces et partage

Un espace a ses propres pages, tags, propriétés, modèles et membres. Chaque compte a un espace personnel, que seul son propriétaire voit. Pour travailler avec d'autres, créez un espace partagé.

## Changer d'espace

Cliquez sur le nom de l'espace en haut de la barre latérale : la liste montre tous les espaces dont vous êtes membre, avec votre rôle dans chacun (**Personnel** pour le vôtre). Cliquez sur l'un d'eux pour l'ouvrir.

![Le menu de l'espace](images/workspace-menu.png)

## Créer un espace partagé

Dans le même menu, choisissez **Nouvel espace partagé**, saisissez le **Nom de l'espace**, puis cliquez sur **Créer l'espace**. Vous en êtes le propriétaire.

![Créer un espace partagé](images/new-workspace.png)

## Membres et rôles

Dans le menu de l'espace, choisissez **Membres et réglages** (**À propos de cet espace** pour votre espace personnel). Ses onglets sont **Général** (nom de l'espace, page d'accueil, largeur des pages par défaut, suppression) et **Assistant IA** pour les propriétaires, **Automatisations** pour les propriétaires et les éditeurs autorisés à les gérer, et **Membres** pour tous dans un espace partagé.

| Rôle             | Ce que le membre peut faire      |
| ---------------- | -------------------------------- |
| **Propriétaire** | modifie tout et gère les membres |
| **Éditeur**      | crée et modifie les pages        |
| **Commentateur** | lit et commente les pages        |
| **Lecteur**      | lit les pages                    |

Les commentaires sont décrits dans [Commentaires](comments.md).

Un propriétaire peut :

- renommer l'espace (onglet **Général** : **Nom de l'espace**, puis **Renommer**) ;
- choisir la **Page d'accueil** de l'espace (onglet **Général**) : la page, le dossier ou la base que **Accueil** ouvre pour chaque membre. Avec **Aucune : la première page**, **Accueil** ouvre la première page de l'arborescence ;
- choisir la **Largeur des pages par défaut** de l'espace (onglet **Général**) : **Étroite**, **Large** ou **Pleine largeur**. Les pages créées à partir de là la prennent, quels que soient leur auteur et la façon de les créer ([Largeur de la page](pages.md#largeur-de-la-page)). Les bases gardent leur propre réglage par défaut ;
- ajouter un membre qui a déjà un compte (onglet **Membres**) : saisissez son adresse dans **Ajouter un compte existant**, choisissez son rôle, puis cliquez sur **Ajouter** ;
- changer le rôle d'un membre ;
- permettre à un éditeur de **Gérer les automatisations** : il crée et gère ses propres automatisations de l'espace ([Automatisations](automations.md)). Sans cette permission, ou avec un autre rôle, ses automatisations sont suspendues ;
- retirer un membre (**Retirer de l'espace**).

Tout membre peut **Quitter l'espace**.

Pour inviter quelqu'un qui n'a pas encore de compte, demandez à l'administrateur du serveur un lien d'invitation vers cet espace ([Administration](administration.md#inviter-quelquun)).

![Ajouter un membre](images/workspace-members.png)

![Choisir la page d'accueil de l'espace](images/workspace-home.png)

## Travailler à plusieurs sur une page

Plusieurs membres peuvent écrire dans la même page en même temps : les modifications de chacun s'affichent chez les autres au fil de la frappe.

Les avatars des autres membres qui ont la page ouverte s'affichent en haut de la page, à côté de ses boutons ; survolez-les pour lire leurs noms. Dans le texte, le curseur et la sélection de chaque membre s'affichent dans sa couleur, avec son nom.

![L'avatar de Bruno en haut de la page, et sa sélection dans le texte](images/presence.png)

Quand un membre ferme la page ou se déconnecte, son avatar et son curseur disparaissent.

## Supprimer un espace partagé

Un propriétaire peut supprimer un espace partagé : dans **Membres et réglages** › **Général**, cliquez sur **Supprimer l'espace…**, saisissez le nom de l'espace dans **Saisissez le nom de l'espace pour confirmer**, puis cliquez sur **Supprimer l'espace**.

![Confirmation de la suppression d'un espace partagé](images/delete-workspace.png)

Tous les membres perdent aussitôt l'accès à l'espace et à ses pages. Il disparaît de leur liste d'espaces, et ses pages sont retirées de leurs appareils, même ceux qui sont ouverts. L'administrateur du serveur peut encore le restaurer pendant 30 jours ([Administration](administration.md#espaces-supprimés)) ; ensuite, il est effacé définitivement avec ses pages et ses fichiers.

Il en va de même sur vos appareils quand vous quittez un espace ou en êtes retiré : il disparaît de la liste, avec ses pages.

## Limitations

- Un espace personnel ne peut être ni partagé, ni supprimé, ni quitté.
- Vous pouvez ajouter au plus 20 membres (ou tentatives) en 10 minutes, tous espaces confondus. Au-delà, le message **Trop de tentatives, réessayez dans quelques minutes** s'affiche ; patientez, puis ajoutez les suivants.
- Les membres ne sont pas prévenus de la suppression d'un espace : il disparaît simplement.
- Les modifications faites hors ligne dans un espace supprimé entre-temps sont perdues.
- Les commentateurs et les lecteurs voient les pages en lecture seule, et ne peuvent pas modifier l'arbre.
- Vos propres autres onglets et appareils ne figurent pas parmi les avatars.
