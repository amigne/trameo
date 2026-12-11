# Notifications

Trameo vous prévient quand quelque chose vous concerne : quelqu'un vous mentionne dans un commentaire, vous répond, ou un administrateur change quelque chose qui vous touche. Vous choisissez où vous êtes prévenu, et de quoi.

## La cloche

**Notifications** dans la barre latérale indique combien sont non lues. Cliquez dessus pour voir les dernières.

![Les notifications, ouvertes depuis la barre latérale](images/notifications.png)

Cliquez sur une notification pour ouvrir sa page ; une notification de commentaire affiche la discussion dans le panneau. **Tout marquer comme lu** remet le compteur à zéro.

Une notification urgente est marquée **Urgent**. Quand l'un de vos canaux échoue de façon répétée, un avertissement reste en haut de la liste jusqu'à ce qu'il fonctionne de nouveau.

## Les canaux

Un canal est un endroit où vous recevez les notifications. Ouvrez votre compte (votre nom en bas de la barre latérale, puis **Mon compte**), puis l'onglet **Notifications**.

![Les réglages des notifications](images/notification-settings.png)

- **Cloche** : la liste de la barre latérale. Elle est toujours active.
- **Courriel** : des messages envoyés à l'adresse de votre compte. Il apparaît comme indisponible quand le serveur ne peut pas envoyer de courriel.
- Des services push que vous ajoutez : ntfy, Gotify, Matrix, Telegram, Signal, Discord, Slack, Pushover et d'autres. Voir [Services push](#services-push--ntfy-et-autres).

Chaque canal sauf la cloche peut être coupé avec **Activé**.

**Envoyer un test** envoie tout de suite une notification de test sur le canal, quoi que vous ayez choisi plus bas, et indique si elle est partie.

### Courriel tout de suite ou en récapitulatif

Sous **Envoi**, choisissez comment partent les courriels :

- **Tout de suite** : un courriel par notification.
- **Récapitulatif horaire** : un courriel par heure, avec toutes les notifications de cette heure.
- **Récapitulatif quotidien** : un courriel par jour, à l'heure que vous choisissez (8 h par défaut), dans votre fuseau horaire.

Les notifications urgentes partent quand même tout de suite. Les services push offrent le même choix.

### Services push : ntfy et autres

**Ajouter un canal**, sous les canaux, ajoute un service push.

![Ajout d'un canal ntfy](images/notification-channel-add.png)

Pour recevoir les notifications sur votre téléphone avec [ntfy](https://ntfy.sh) :

1. Installez l'application ntfy sur votre téléphone (Android ou iOS).
2. Dans l'application, abonnez-vous à un sujet. Sur le serveur public `ntfy.sh`, quiconque connaît un sujet peut le lire : choisissez un nom long et difficile à deviner, comme `trameo-ana-x7k2p9`.
3. Dans Trameo, cliquez sur **Ajouter un canal**, donnez-lui un **Nom** (par exemple « Mon téléphone ») et gardez ntfy comme **Service**.
4. Sous **Serveur**, gardez `https://ntfy.sh`, ou saisissez l'adresse de votre propre serveur ntfy.
5. Sous **Sujet**, saisissez le même sujet que dans l'application.
6. Si votre serveur l'exige, saisissez un **Jeton d'accès (facultatif)** (il commence par `tk_`).
7. Cliquez sur **Ajouter**, puis sur **Envoyer un test** : la notification s'affiche sur votre téléphone.

Pour un autre service, choisissez **Autre service (adresse Apprise)** et saisissez son adresse au [format Apprise](https://github.com/caronc/apprise/wiki), par exemple `gotifys://gotify.example.org/jeton` ou `tgram://jeton-du-bot/id-du-chat`. Les services joints par le web sont acceptés.

L'adresse est enregistrée chiffrée et n'est plus affichée : le canal montre seulement le service et son serveur. **Modifier** donne au canal un nouveau nom ou une nouvelle adresse ; **Retirer** le supprime.

**Titre et lien seulement** envoie le titre de chaque notification et le lien vers la page, sans aucun texte de vos pages. C'est conseillé pour les services publics comme `ntfy.sh`. Sur ntfy et Gotify, la sévérité d'une notification fixe sa priorité.

Un nouveau canal push reçoit les notifications hautes et urgentes ; changez cela sous [Ce que vous recevez](#ce-que-vous-recevez).

## La sévérité

Chaque notification a une sévérité : basse, normale, haute ou urgente. Chaque type de notification a la sienne ; par exemple, une mention est normale et une réponse est basse.

## Ce que vous recevez

Le tableau **Ce que vous recevez** a une ligne par type de notification et une colonne par canal. Dans chaque case, choisissez les sévérités que vous acceptez sur ce canal :

- **Toutes** ;
- **Normale et au-dessus** ;
- **Haute et urgente** ;
- **Urgentes seulement** ;
- **Aucune notification**.

Une notification en dessous de ce que vous acceptez sur un canal n'y arrive pas. Par défaut, la cloche accepte tout et le courriel accepte les notifications hautes et urgentes.

La notification **Canaux en échec** est toujours affichée dans la cloche.

## Les heures calmes

Activez **Retenir les notifications pendant les heures calmes, dans votre fuseau horaire**, puis choisissez les heures avec **Depuis** et **À**. Pendant ces heures, les notifications attendent avant de partir vers vos canaux, et partent à la fin des heures calmes. La cloche les affiche quand même tout de suite.

Avec **Laisser passer les notifications urgentes**, les urgentes ne sont pas retenues.

## Ce qui ne vous notifie pas

- Ce que vous avez fait vous-même.
- Les pages que vous ne pouvez plus lire : leurs notifications ne sont pas affichées.

## Hors ligne

Les notifications et leurs réglages demandent le réseau.

## Limitations

- Les courriels partent seulement à l'adresse de votre compte.
- Les services push de votre réseau local fonctionnent seulement si l'administrateur l'autorise.
- Les services push sont indisponibles quand le serveur n'a pas de clé des secrets.
- Les courriels contiennent un lien vers la page seulement quand le serveur est réglé pour cela.
- Les notifications sont gardées 90 jours.
