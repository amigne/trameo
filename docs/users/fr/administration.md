# Administration

Cette section s'adresse à l'administrateur du serveur Trameo. Pour installer ou mettre à jour le serveur lui-même, voir [Installer et mettre à jour un serveur](installation.md). Cliquez sur votre nom en bas de la barre latérale, puis sur **Administration**.

Les onglets de gauche sont regroupés en rubriques :

- **Instance** : **Sauvegardes**, **Modules**, **Assistant IA**, **Export PDF** ;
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
- **Désactiver le compte** déconnecte la personne sur tous ses appareils, révoque ses jetons d'API et l'empêche de se connecter ; ses automatisations sont suspendues à leur prochaine exécution, et son contenu reste en place. **Réactiver le compte** lui permet de se connecter de nouveau avec son mot de passe habituel.
- **Réinitialiser le mot de passe** déconnecte la personne sur tous ses appareils, révoque ses jetons d'API et affiche un mot de passe temporaire, une seule fois. Cliquez sur **Copier** et transmettez-le à la personne : elle se connecte avec dans les 7 jours, et doit aussitôt choisir un nouveau mot de passe.
- **Supprimer le compte** montre d'abord ce que deviennent les espaces de la personne, puis supprime le compte définitivement une fois confirmé. Aucun contenu n'est perdu :
  - son espace personnel devient un espace partagé, dont vous devenez propriétaire ;
  - vous devenez propriétaire des espaces partagés dont elle était la seule propriétaire ;
  - elle quitte les autres espaces partagés.

Vous ne pouvez ni désactiver, ni réinitialiser le mot de passe, ni supprimer votre propre compte depuis cet écran. Pour supprimer votre propre compte, voir [Supprimer votre compte](getting-started.md#supprimer-votre-compte).

## Jetons d'API

L'onglet **Jetons d'API** liste tous les jetons d'accès du serveur, avec le nom et l'adresse de leur propriétaire, leur accès, leurs espaces, leur expiration et leur dernière utilisation (voir [Jetons d'API](getting-started.md#jetons-dapi)). Cliquez sur **Révoquer** pour arrêter un jeton aussitôt : la personne garde son compte et ses autres jetons.

Désactiver un compte révoque ses jetons : une fois le compte réactivé, la personne en crée de nouveaux. Ceux d'un compte supprimé sont supprimés avec lui.

## Applications connectées

Les assistants d'IA qui ajoutent Trameo comme connecteur (Claude, ChatGPT…) se connectent par OAuth ([étapes et hôtes de chaque assistant](connect-ai-tools.md)). Dans **Applications connectées**, choisissez les **Applications autorisées à se connecter** :

- **Désactivé : aucune application ne peut se connecter** (par défaut) ;
- **Toute application** ;
- **Les applications qui redirigent vers les hôtes ci-dessous** : listez-les, un par ligne, par exemple `claude.ai`, `chatgpt.com`, ou `localhost` pour les applications installées sur l'ordinateur de la personne ; une application qui ouvre son propre schéma d'adresse (`com.example.app:/…`) se liste par ce schéma suivi de deux-points (`com.example.app:`) ; `*.example.org` autorise ses sous-domaines ;
- **Chaque application, une fois approuvée par un administrateur** : une nouvelle application affiche **En attente d'approbation** jusqu'à ce que vous cliquiez sur **Approuver**.

Choisir ce dernier réglage ne remet pas en attente les applications inscrites sous un autre : elles restent approuvées. Relisez la liste des **Applications inscrites** après l'avoir choisi, et supprimez celles dont vous ne voulez pas.

Le serveur doit pour cela connaître son adresse publique. Dans son fichier `.env`, donnez à `TRAMEO_PUBLIC_URL` l'adresse à laquelle on ouvre Trameo, par exemple `https://notes.example.org`, puis lancez `docker compose up -d`. D'ici là, aucune application ne peut se connecter, et un avertissement le signale dans cet onglet.

La liste des **Applications inscrites** montre chacune avec les adresses vers lesquelles elle redirige et son nombre de connexions. Supprimer une application la déconnecte de tous les comptes. Revenir à **Désactivé : aucune application ne peut se connecter** arrête aussitôt les nouvelles connexions, et les applications connectées dans l'heure.

## Espaces supprimés

L'onglet **Espaces supprimés** liste les espaces partagés que leurs propriétaires ont supprimés, et les espaces personnels des personnes qui ont supprimé leur propre compte, avec qui les a supprimés, quand, et la date à laquelle ils seront effacés définitivement, 30 jours après leur suppression.

![Un espace supprimé, dans l'administration](images/admin-deleted-workspaces.png)

**Restaurer** rend un espace à ses membres, avec ses pages, sans changer leurs rôles. Si aucun de ses propriétaires n'a encore de compte, vous en devenez propriétaire.

## Sauvegardes

L'onglet **Sauvegardes** montre l'état des sauvegardes du serveur :

- quand les sauvegardes ont lieu, et combien sont gardées ;
- les alertes prévues si une sauvegarde échoue ou est trop ancienne ;
- chaque sauvegarde avec sa date, sa taille et son état : **Prouvée** (restaurée avec succès lors d'un essai), **Échec**, **En cours** ou **Non prouvée**.

**Sauvegarder maintenant** lance une sauvegarde aussitôt. Les réglages, les copies sur une autre machine, le chiffrement et la restauration sont expliqués dans [Sauvegarder et restaurer](backup.md).

Quand la dernière sauvegarde a échoué ou est en retard, un avertissement (**Sauvegarde en échec** ou **Sauvegarde en retard**) apparaît au-dessus de votre nom dans la barre latérale ; cliquez dessus pour ouvrir **Administration**.

## Modules

Les modules d'extension ajoutent des blocs à l'éditeur et des étapes aux automatisations. L'onglet **Modules** les installe, les met à jour et les supprime pour toute l'instance. Seuls les administrateurs de l'instance voient cet onglet.

### Sécurité

Un module s'exécute avec tous les droits de Trameo. Son code s'exécute sur le serveur et dans le navigateur de chaque membre. Il peut lire tous les espaces, les secrets enregistrés et la base de données, accéder au réseau, et empêcher Trameo de fonctionner. N'installez que des modules de personnes de confiance.

Avant d'installer ou de mettre à jour un module, Trameo affiche :

- son nom, sa version, son auteur, sa licence et l'adresse de sa source ;
- la somme de contrôle SHA-256 de son paquet ;
- si le paquet est signé : **Signé par une clé de confiance**, **Signé par une clé qui n'est pas reconnue ici** ou **Non signé**, avec un avertissement renforcé pour les deux derniers cas ;
- les permissions qu'il déclare (réseau, fichiers, notifications, pages, espaces, secrets), affichées pour information : elles ne sont pas appliquées. Une mise à jour marque les permissions qu'elle ajoute comme **(nouvelle)** ;
- les parties de Trameo qu'il utilise hors de l'API des modules, s'il y en a.

Vous confirmez en tapant l'identifiant du module.

### Installer ou mettre à jour un module

1. Cliquez sur **Installer depuis un paquet…** et choisissez le fichier `.zip` du module, ou collez l'adresse `https://` du paquet et cliquez sur **Vérifier le paquet**.
2. Lisez ce que Trameo affiche, tapez l'identifiant du module, puis cliquez sur **Installer le module** (ou **Mettre à jour le module**).

![Examen d'un module avant son installation](images/admin-modules.png)

Trameo redémarre en quelques secondes pour charger le module. Ses blocs apparaissent alors dans le menu « / » sur tous les appareils, en ligne comme hors ligne. Une mise à jour fait passer les blocs déjà présents dans les pages à la nouvelle version du module.

### Gérer les modules installés

Chaque module installé affiche sa version, sa signature et son état : **En service**, **Désactivé**, ou la raison pour laquelle il n'est pas chargé, par exemple **Non chargé : son paquet a changé depuis son installation**.

- **Activé** active ou désactive le module.
- **Où il peut être utilisé** : **Tous les espaces**, ou seulement les espaces que vous cochez. Décochez le dernier, et rien ne change tant que vous n'en cochez pas un autre ou ne cliquez pas sur **Autoriser tous les espaces**. Ailleurs, ses blocs restent visibles mais ne peuvent pas être insérés.
- **Supprimer** vous demande de taper l'identifiant du module. Ses blocs restent dans les pages, affichés comme non pris en charge, et les automatisations qui l'utilisent sont suspendues.

Désactiver ou supprimer un module suspend aussi les automatisations qui l'utilisent. Le limiter à certains espaces suspend celles des autres espaces.

Le **Journal d'audit** liste chaque installation, mise à jour, modification et suppression, avec son auteur, sa date et la somme de contrôle du paquet.

### Recharger après un changement

Quand les modules du serveur changent (un module installé, mis à jour, activé ou désactivé, supprimé, ou ses espaces modifiés), une barre en haut de la page indique **Les modules de ce serveur ont changé.** sur tous les appareils, dans le navigateur comme dans les applications Windows et Android. **Recharger** recharge l'application avec les nouveaux modules ; d'ici là, elle garde les modules qu'elle a chargés. La barre peut aussi être fermée sans recharger.

![La barre affichée quand les modules du serveur ont changé](images/modules-changed.png)

### Mode sans échec

Si un module empêche Trameo de démarrer, le serveur peut démarrer en mode sans échec, sans aucun module d'extension. Un avertissement s'affiche alors en haut de l'onglet **Modules** : supprimez ou désactivez le module, puis redémarrez sans le mode sans échec.

## Assistant IA

L'onglet **Assistant IA** active ou désactive l'assistant pour toute l'instance et règle ses clés, les modèles autorisés, la recherche sémantique, les serveurs MCP dont il peut utiliser les outils, et la durée de conservation des conversations : voir [Assistant IA](ai-assistant.md#pour-ladministrateur).

## Export PDF

L'onglet **Export PDF** choisit ce que fait **Exporter en PDF**, dans le menu d'une page :

- **Impression par le navigateur** (par défaut) ouvre la fenêtre d'impression, où chacun choisit « Enregistrer au format PDF » ;
- **Produit par le serveur** télécharge directement le PDF, mis en page de la même façon pour tout le monde.

![L'onglet Export PDF, dans l'administration](images/admin-pdf.png)

**Produit par le serveur** ne peut être choisi que tant que le service de rendu du serveur tourne ; il se [démarre sur le serveur](installation.md#services-facultatifs). S'il ne répond plus, les pages s'impriment par le navigateur jusqu'à son retour.

## Limitations

- Un PDF produit par le serveur montre la page telle qu'elle est enregistrée sur le serveur : les modifications encore en cours d'envoi depuis un appareil n'y figurent pas.
- Les permissions déclarées par un module ne sont pas appliquées.
- Installer, mettre à jour, désactiver ou supprimer un module redémarre Trameo : les membres connectés sont reconnectés au bout de quelques secondes.
- Les paquets des modules installés ne font pas partie des sauvegardes : après la restauration d'une sauvegarde sur un nouveau serveur, installez de nouveau les modules.
- Le mode sans échec, les clés de signature de confiance et la taille maximale d'un paquet se règlent sur le serveur, pas dans l'application.
- Un espace supprimé ne peut plus être restauré une fois effacé, ni être effacé avant sa date.
- La restauration d'une sauvegarde, le chiffrement des sauvegardes et le réglage des alertes se font sur le serveur, pas dans l'application.
- Un mot de passe temporaire ne peut plus être affiché une fois **Terminé** cliqué : réinitialisez de nouveau le mot de passe.
- Un lien d'invitation ne peut plus être affiché une fois sa fenêtre fermée : annulez-le et créez-en un nouveau.
