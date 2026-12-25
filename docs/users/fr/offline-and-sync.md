# Hors ligne et synchronisation

## Travailler sans réseau

Les pages que vous ouvrez sont gardées sur votre appareil. Quand le serveur est injoignable, le haut de la page affiche **Hors ligne** : vous pouvez continuer à lire et à écrire ces pages, et en créer de nouvelles. Vos modifications partent dès le retour de la connexion (**Synchronisation…**, puis **Synchronisé**).

Les fichiers ajoutés hors ligne attendent sur votre appareil (« En attente du réseau · gardé sur cet appareil ») et partent au retour de la connexion.

![L'état « Hors ligne » en haut de la page](images/offline.png)

## Plusieurs appareils et plusieurs personnes

Une même page peut être ouverte sur plusieurs appareils, ou par plusieurs membres d'un espace en même temps : les modifications faites de chaque côté sont fusionnées, rien n'est perdu.

## Après une restauration du serveur

Si votre serveur a été restauré depuis une sauvegarde, un appareil qui contient des modifications que le serveur n'a plus affiche la fenêtre **L'instance a été restaurée**. Elle liste les **Pages modifiées** et les fichiers pas encore envoyés. Cliquez sur **Télécharger (Markdown)** pour garder une copie de ces modifications, puis sur **Continuer** ; ou sur **Continuer sans télécharger**. L'appareil repart alors du serveur restauré.

## Quand la session se termine

Si votre session se termine alors que cet appareil contient des modifications pas encore envoyées (elle a expiré, ou vous l'avez fermée depuis un autre appareil), elles restent sur l'appareil et l'écran de connexion le signale. Connectez-vous avec le même compte pour les envoyer. **Effacer ces modifications** les supprime ; la connexion d'un autre compte les supprime aussi.

## Limitations

- Une page jamais ouverte sur cet appareil n'est pas disponible hors ligne.
- Hors ligne, la recherche ne trouve que les titres, et les autres emplacements d'un bloc synchronisé ne se listent pas.
- **Se déconnecter** efface les copies gardées sur cet appareil : attendez **Synchronisé** avant de vous déconnecter, sinon les modifications pas encore envoyées sont perdues.
- La fenêtre affichée après une restauration télécharge le texte des pages modifiées ; les changements des bases de données et de l'arbre n'y figurent pas.
