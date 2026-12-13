# Application de bureau (Windows)

Trameo pour Windows est une application installée sur votre ordinateur. Elle offre la même interface que le navigateur, s'ouvre sans réseau et se synchronise avec votre serveur Trameo.

## Installation

1. Téléchargez `Trameo-<version>-windows-x64-setup.exe` depuis la page de la version de Trameo (demandez à l'administrateur de votre serveur quelle version prendre).
2. Ouvrez le fichier. Windows peut signaler que l'application vient d'un éditeur inconnu : cliquez sur « Informations complémentaires », puis sur « Exécuter quand même ».
3. L'installation ne demande pas de droits d'administrateur. Trameo apparaît ensuite dans le menu Démarrer.

Windows 10 et 11 sont pris en charge.

## Connexion à votre serveur

Au premier lancement, la fenêtre **Se connecter à un serveur** demande :

- l'**Adresse du serveur** : l'adresse que vous utilisez dans le navigateur, par exemple `notes.example.org` ;
- votre **Adresse e-mail** et votre **Mot de passe**.

Cliquez sur **Se connecter**. L'application ouvre alors vos espaces de travail comme dans le navigateur.

![Connexion de l'application de bureau à un serveur](images/desktop-connect.png)

Chaque ordinateur où vous vous connectez apparaît dans votre compte, sous **Mon compte** → **Jetons d'API**, avec le nom de l'ordinateur, par exemple « Trameo for Windows (LAPTOP-ANA) ». Cliquez sur **Révoquer**, dans un navigateur, pour déconnecter un ordinateur perdu ou vendu.

Si l'administrateur vous a donné un mot de passe temporaire, choisissez d'abord votre propre mot de passe dans un navigateur, puis connectez-vous dans l'application.

## Travail hors ligne

L'application s'ouvre même sans réseau, avec les pages conservées sur l'ordinateur. Le haut de la page affiche **Hors ligne** ; vos modifications sont envoyées dès que le serveur est de nouveau joignable (**Synchronisé**). Voir [Hors ligne et synchronisation](offline-and-sync.md).

## Dans un navigateur

L'administration de l'instance et, dans **Mon compte**, les onglets **Mot de passe**, **Appareils**, **Jetons d'API** et **Supprimer mon compte** se font uniquement dans un navigateur. Dans l'application, ils affichent une courte explication et **Ouvrir dans le navigateur**, qui ouvre la même fenêtre de Trameo dans votre navigateur.

![Dans l'application, l'administration renvoie vers le navigateur](images/desktop-browser-only.png)

## Liens, téléchargements et déconnexion

- Les liens vers d'autres sites s'ouvrent dans votre navigateur habituel.
- Les exports et les fichiers joints sont enregistrés dans votre dossier Téléchargements.
- **Se déconnecter** (sous votre nom, en bas de la barre latérale) déconnecte l'ordinateur du serveur et efface les pages conservées : attendez d'abord **Synchronisé**.

## Mise à jour

Téléchargez l'installateur de la nouvelle version et ouvrez-le : il remplace la version précédente et garde votre connexion et vos pages.

Utilisez l'application de la même version que votre serveur. Quand elles diffèrent, une barre en haut de la fenêtre l'indique, avec les deux versions ; fermez-la avec **Fermer** jusqu'au prochain lancement.

![L'application signale que le serveur a une autre version](images/desktop-version-warning.png)

## Limitations

- L'application ne se met pas à jour toute seule.
- L'installateur n'est pas signé : Windows affiche un avertissement à l'installation.
- Les réponses de l'assistant IA s'affichent d'un bloc, pas mot à mot.
- Un seul serveur et un seul compte à la fois.
- Un nouveau compte, une invitation ou un mot de passe oublié se gèrent dans le navigateur.
