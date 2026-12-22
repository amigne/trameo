# Application Android

Trameo pour Android affiche vos pages sur votre téléphone, s'ouvre sans réseau et se synchronise avec votre serveur Trameo.

## Installation

1. Sur le téléphone, téléchargez `Trameo-<version>-android-arm64.apk` depuis la page de la version de Trameo (demandez à l'administrateur de votre serveur quelle version prendre).
2. Ouvrez le fichier. Android demande d'autoriser l'installation d'applications depuis cette source (votre navigateur ou votre gestionnaire de fichiers) : autorisez-la, puis installez.
3. Trameo apparaît ensuite parmi vos applications.

Android 7 ou plus récent est nécessaire, sur un téléphone 64 bits.

## Connexion à votre serveur

Au premier lancement, la fenêtre **Se connecter à un serveur** demande l'**Adresse du serveur**, votre **Adresse e-mail** et votre **Mot de passe**, comme dans l'[application de bureau](desktop-app.md). Touchez **Se connecter**.

Le téléphone apparaît dans votre compte, sous **Mon compte** → **Jetons d'API**, avec le modèle du téléphone, par exemple « Trameo for Android (Pixel 9) ». Touchez **Révoquer**, dans un navigateur, pour déconnecter un téléphone perdu.

La connexion est gardée sur le téléphone, chiffrée avec une clé que le matériel sécurisé du téléphone détient et ne livre jamais. Si les données de l'application sont effacées, ou si les réglages de sécurité du téléphone changent cette clé, l'application vous demande de vous connecter à nouveau.

![Connecter l'application à un serveur](images/phone-connect.png)

## Sur un écran de téléphone

Trameo reste entre la barre d'état et la barre de navigation du téléphone, et au-dessus du clavier, en position verticale comme horizontale. Les zones derrière ces barres prennent le fond du thème clair ou sombre.

La barre latérale est masquée : touchez **Déplier la barre latérale** en haut à gauche de la page pour l'ouvrir par-dessus la page. Elle se ferme quand vous ouvrez une page, ou quand vous touchez à côté.

![Trameo sur un téléphone, barre latérale ouverte](images/phone.png)

Le reste de Trameo fonctionne comme sur un ordinateur : le menu « / » pour insérer des blocs, les bases de données (faites glisser un tableau sur le côté), la recherche, les commentaires et les réglages de votre compte.

## Dans un navigateur

L'administration de l'instance et, dans **Mon compte**, les onglets **Mot de passe**, **Appareils**, **Jetons d'API** et **Supprimer mon compte** se font uniquement dans un navigateur. Dans l'application, ils affichent une courte explication et **Ouvrir dans le navigateur**, qui ouvre la même fenêtre de Trameo dans votre navigateur.

## Travail hors ligne

L'application s'ouvre même sans réseau, avec les pages conservées sur le téléphone. Vos modifications sont envoyées dès que le serveur est de nouveau joignable (**Synchronisé**). Voir [Hors ligne et synchronisation](offline-and-sync.md).

## Mise à jour

Téléchargez l'APK de la nouvelle version et ouvrez-le : il remplace la version précédente et garde votre connexion et vos pages.

Utilisez l'application de la même version que votre serveur. Quand elles diffèrent, une barre en haut de la fenêtre l'indique, avec les deux versions ; fermez-la avec **Fermer** jusqu'au prochain lancement.

## Limitations

- Le serveur doit être joignable en HTTPS.
- Les exports et les fichiers joints ne se téléchargent pas depuis l'application : utilisez un navigateur.
- L'application ne se met pas à jour toute seule.
- Un seul serveur et un seul compte à la fois.
- Les liens vers d'autres sites s'ouvrent dans le navigateur du téléphone.
- Les sauvegardes Android et les transferts vers un nouveau téléphone n'incluent pas les données de l'application : connectez de nouveau le nouveau téléphone à votre serveur.
