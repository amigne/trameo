# Administration

Cette section s'adresse à l'administrateur du serveur Trameo. Cliquez sur votre nom en bas de la barre latérale, puis sur **Administration**.

Les onglets de gauche sont regroupés en rubriques :

- **Instance** : **Sauvegardes**, **Assistant IA**, **Export PDF** ;
- **Personnes** : **Invitations**, **Comptes**, **Jetons d'API** ;
- **Espaces** : **Espaces supprimés**.

Cliquez sur un onglet pour afficher ses réglages à droite. Au clavier, les flèches haut et bas passent d'un onglet à l'autre. Sur un écran étroit, comme celui d'un téléphone, choisissez l'onglet dans la liste en haut de la fenêtre.

## Inviter quelqu'un

Les nouveaux comptes se créent depuis des liens d'invitation. Dans l'onglet **Invitations**, sous **Inviter quelqu'un** :

1. **Adresse e-mail** (facultative) : la personne qui peut utiliser le lien. Sans adresse, n'importe qui peut l'utiliser.
2. **Rejoindre l'espace** : un espace partagé que le nouveau compte rejoint, ou **Aucun (espace personnel seulement)**.
3. **Rôle** : le rôle dans cet espace ([Espaces et partage](workspaces-and-sharing.md#membres-et-rôles)).
4. Cliquez sur **Créer un lien d'invitation**, puis sur **Copier**, et envoyez le lien à la personne. Si la copie échoue, le lien est sélectionné : appuyez sur Ctrl+C (⌘C) pour le copier.

Le lien ne sert qu'une fois et expire au bout de 7 jours ; il n'est affiché qu'une fois. **Invitations en attente** liste les liens pas encore utilisés, avec leur date d'expiration ; **Annuler l'invitation** rend un lien inutilisable.

## Comptes

L'onglet **Comptes** liste tous les comptes du serveur, avec leur nom et leur adresse. Les administrateurs sont signalés par **Administrateur**, les comptes désactivés par **Désactivé**, et votre propre compte par **vous**. Sous chaque adresse, **Fichiers** indique l'espace occupé par les fichiers que le compte a ajoutés, dans tous les espaces, et le quota de stockage de chaque compte quand le serveur en fixe un.

![Les comptes du serveur, pendant la suppression de l'un d'eux](images/admin-accounts.png)

Cliquez sur le bouton « ⋯ » (**Actions**) à côté d'un compte pour agir dessus :

- **Nommer administrateur** donne au compte l'accès à **Administration** ; **Retirer le rôle d'administrateur** le lui retire. Le serveur garde toujours au moins un administrateur.
- **Désactiver le compte** déconnecte la personne sur tous ses appareils et l'empêche de se connecter ; son contenu reste en place. **Réactiver le compte** lui permet de se connecter de nouveau avec son mot de passe habituel.
- **Réinitialiser le mot de passe** déconnecte la personne sur tous ses appareils, révoque ses jetons d'API et affiche un mot de passe temporaire, une seule fois. Cliquez sur **Copier** et transmettez-le à la personne : elle se connecte avec dans les 7 jours, et doit aussitôt choisir un nouveau mot de passe.
- **Supprimer le compte** montre d'abord ce que deviennent les espaces de la personne, puis supprime le compte définitivement une fois confirmé. Aucun contenu n'est perdu :
  - son espace personnel devient un espace partagé, dont vous devenez propriétaire ;
  - vous devenez propriétaire des espaces partagés dont elle était la seule propriétaire ;
  - elle quitte les autres espaces partagés.

Vous ne pouvez ni désactiver, ni réinitialiser le mot de passe, ni supprimer votre propre compte depuis cet écran. Pour supprimer votre propre compte, voir [Supprimer votre compte](getting-started.md#supprimer-votre-compte).

## Jetons d'API

L'onglet **Jetons d'API** liste tous les jetons d'accès du serveur, avec le nom et l'adresse de leur propriétaire, leur accès, leurs espaces, leur expiration et leur dernière utilisation (voir [Jetons d'API](getting-started.md#jetons-dapi)). Cliquez sur **Révoquer** pour arrêter un jeton aussitôt : la personne garde son compte et ses autres jetons.

Les jetons d'un compte désactivé ne fonctionnent plus tant que le compte n'est pas réactivé ; ceux d'un compte supprimé sont supprimés avec lui.

## Espaces supprimés

L'onglet **Espaces supprimés** liste les espaces partagés que leurs propriétaires ont supprimés, et les espaces personnels des personnes qui ont supprimé leur propre compte, avec qui les a supprimés, quand, et la date à laquelle ils seront effacés définitivement, 30 jours après leur suppression.

![Un espace supprimé, dans l'administration](images/admin-deleted-workspaces.png)

**Restaurer** rend un espace à ses membres, avec ses pages, sans changer leurs rôles. Si aucun de ses propriétaires n'a encore de compte, vous en devenez propriétaire.

## Sauvegardes

L'onglet **Sauvegardes** montre l'état des sauvegardes du serveur :

- quand les sauvegardes ont lieu, et combien sont gardées ;
- les alertes prévues si une sauvegarde échoue ou est trop ancienne ;
- chaque sauvegarde avec sa date, sa taille et son état : **Prouvée** (restaurée avec succès lors d'un essai), **Échec**, **En cours** ou **Non prouvée**.

**Sauvegarder maintenant** lance une sauvegarde aussitôt.

Quand la dernière sauvegarde a échoué ou est en retard, un avertissement (**Sauvegarde en échec** ou **Sauvegarde en retard**) apparaît au-dessus de votre nom dans la barre latérale ; cliquez dessus pour ouvrir **Administration**.

## Assistant IA

L'onglet **Assistant IA** active ou désactive l'assistant pour toute l'instance et règle ses clés, les modèles autorisés, la recherche sémantique, les serveurs MCP dont il peut utiliser les outils, et la durée de conservation des conversations : voir [Assistant IA](ai-assistant.md#pour-ladministrateur).

## Export PDF

L'onglet **Export PDF** choisit ce que fait **Exporter en PDF**, dans le menu d'une page :

- **Impression par le navigateur** (par défaut) ouvre la fenêtre d'impression, où chacun choisit « Enregistrer au format PDF » ;
- **Produit par le serveur** télécharge directement le PDF, mis en page de la même façon pour tout le monde.

![L'onglet Export PDF, dans l'administration](images/admin-pdf.png)

**Produit par le serveur** ne peut être choisi que tant que le service de rendu du serveur tourne ; il se démarre sur le serveur. S'il ne répond plus, les pages s'impriment par le navigateur jusqu'à son retour.

## Limitations

- Un PDF produit par le serveur montre la page telle qu'elle est enregistrée sur le serveur : les modifications encore en cours d'envoi depuis un appareil n'y figurent pas.
- Un espace supprimé ne peut plus être restauré une fois effacé, ni être effacé avant sa date.
- La restauration d'une sauvegarde, le chiffrement des sauvegardes et le réglage des alertes se font sur le serveur, pas dans l'application.
- Un mot de passe temporaire ne peut plus être affiché une fois **Terminé** cliqué : réinitialisez de nouveau le mot de passe.
- Un lien d'invitation ne peut plus être affiché une fois sa fenêtre fermée : annulez-le et créez-en un nouveau.
