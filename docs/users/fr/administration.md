# Administration

Cette section s'adresse à l'administrateur du serveur Trameo. Cliquez sur votre nom en bas de la barre latérale, puis sur **Administration**.

## Inviter quelqu'un

Les nouveaux comptes se créent depuis des liens d'invitation. Dans **Inviter quelqu'un** :

1. **Adresse e-mail** (facultative) : la personne qui peut utiliser le lien. Sans adresse, n'importe qui peut l'utiliser.
2. **Rejoindre l'espace** : un espace partagé que le nouveau compte rejoint, ou **Aucun (espace personnel seulement)**.
3. **Rôle** : le rôle dans cet espace ([Espaces et partage](workspaces-and-sharing.md#membres-et-rôles)).
4. Cliquez sur **Créer un lien d'invitation**, puis sur **Copier**, et envoyez le lien à la personne. Si la copie échoue, le lien est sélectionné : appuyez sur Ctrl+C (⌘C) pour le copier.

Le lien ne sert qu'une fois et expire au bout de 7 jours ; il n'est affiché qu'une fois. **Invitations en attente** liste les liens pas encore utilisés, avec leur date d'expiration ; **Annuler l'invitation** rend un lien inutilisable.

## Comptes

**Comptes** liste tous les comptes du serveur, avec leur nom et leur adresse. L'administrateur est signalé par **Administrateur**.

## Sauvegardes

**Sauvegardes** montre l'état des sauvegardes du serveur :

- quand les sauvegardes ont lieu, et combien sont gardées ;
- les alertes prévues si une sauvegarde échoue ou est trop ancienne ;
- chaque sauvegarde avec sa date, sa taille et son état : **Prouvée** (restaurée avec succès lors d'un essai), **Échec**, **En cours** ou **Non prouvée**.

**Sauvegarder maintenant** lance une sauvegarde aussitôt.

Quand la dernière sauvegarde a échoué ou est en retard, un avertissement (**Sauvegarde en échec** ou **Sauvegarde en retard**) apparaît au-dessus de votre nom dans la barre latérale ; cliquez dessus pour ouvrir **Administration**.

## Limitations

- La réinitialisation d'un mot de passe oublié, la restauration d'une sauvegarde et le réglage des alertes se font sur le serveur, pas dans l'application.
- Un lien d'invitation ne peut plus être affiché une fois sa fenêtre fermée : annulez-le et créez-en un nouveau.
