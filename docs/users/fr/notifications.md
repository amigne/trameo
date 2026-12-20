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
- Des notifications sur vos appareils, par le navigateur ou l'application installée. Voir [Notifications sur cet appareil](#notifications-sur-cet-appareil).
- Des services push que vous ajoutez : ntfy, Gotify, Matrix, Telegram, Signal, Discord, Slack, Pushover et d'autres. Voir [Services push](#services-push--ntfy-et-autres).
- Des webhooks que vous ajoutez, pour vos propres outils. Voir [Webhooks](#webhooks).

Chaque canal sauf la cloche peut être coupé avec **Activé**.

**Envoyer un test** envoie tout de suite une notification de test sur le canal, quoi que vous ayez choisi plus bas, et indique si elle est partie.

### Courriel tout de suite ou en récapitulatif

Sous **Envoi**, choisissez comment partent les courriels :

- **Tout de suite** : un courriel par notification.
- **Récapitulatif horaire** : un courriel par heure, avec toutes les notifications de cette heure.
- **Récapitulatif quotidien** : un courriel par jour, à l'heure que vous choisissez (8 h par défaut), dans votre fuseau horaire.

Les notifications urgentes partent quand même tout de suite. Les services push offrent le même choix.

### Notifications sur cet appareil

Trameo peut afficher les notifications par votre navigateur ou l'application installée, comme les autres applications de votre ordinateur ou téléphone, même quand Trameo est en arrière-plan ou fermé.

1. Ouvrez votre compte, puis l'onglet **Notifications**, sur l'appareil qui doit les recevoir.
2. Cliquez sur **Recevoir les notifications sur cet appareil**, puis autorisez les notifications quand le navigateur le demande.
3. Cliquez sur **Envoyer un test** sur le nouveau canal : une notification s'affiche sur l'appareil.

Chaque appareil qui reçoit les notifications apparaît dans les canaux avec son navigateur et son système, par exemple « Firefox · Linux » ; celui que vous utilisez est marqué **cet appareil**. Cliquer sur une notification ouvre sa page dans Trameo. **Retirer** arrête les notifications sur cet appareil, tout comme **Se déconnecter** dans le navigateur. Un appareil qui ne peut plus les recevoir (navigateur réinitialisé, ou notifications coupées dans le navigateur) est retiré de lui-même.

Un nouvel appareil reçoit les notifications normales, hautes et urgentes.

Sur un iPhone ou un iPad, ajoutez d'abord Trameo à l'écran d'accueil (Partager, puis « Sur l'écran d'accueil »), ouvrez-le depuis là, puis activez les notifications. Sur un Mac, Safari les prend en charge directement.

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

Pour un autre service, choisissez **Autre service (adresse Apprise)** et saisissez son adresse au [format Apprise](https://github.com/caronc/apprise/wiki), par exemple `gotifys://gotify.example.org/jeton` ou `tgram://jeton-du-bot/id-du-chat`. Les services joints par le web sont acceptés, un service par canal.

L'adresse est enregistrée chiffrée et n'est plus affichée : le canal montre seulement le service et son serveur. **Modifier** donne au canal un nouveau nom ou une nouvelle adresse ; **Retirer** le supprime.

**Titre et lien seulement** envoie le titre de chaque notification et le lien vers la page, sans aucun texte de vos pages. C'est conseillé pour les services publics comme `ntfy.sh`. Sur ntfy et Gotify, la sévérité d'une notification fixe sa priorité.

Un nouveau canal push reçoit les notifications hautes et urgentes ; changez cela sous [Ce que vous recevez](#ce-que-vous-recevez).

### Webhooks

Un webhook envoie chaque notification à une adresse web de votre choix, pour vos propres outils ou des services qu'aucun service push ne couvre. Cliquez sur **Ajouter un canal** et choisissez **Webhook** comme **Service** :

![Ajout d'un webhook](images/notification-webhook.png)

- **Adresse (URL)** : là où les notifications sont envoyées, par une requête `POST`.
- **En-têtes (facultatif), un « Nom: valeur » par ligne** : par exemple `Authorization: Bearer …` si le service destinataire demande une clé.
- **Secret de signature (facultatif)** : **Générer** en crée un. Copiez-le tout de suite dans le service destinataire : il n'est plus affiché. Un webhook signé est marqué **signé** dans la liste.

L'adresse, les en-têtes et le secret sont enregistrés chiffrés. **Envoyer un test** envoie une notification de test. Un nouveau webhook reçoit les notifications de toutes les sévérités.

Chaque requête porte un corps JSON :

```json
{
  "version": 1,
  "kind": "notification",
  "sent_at": "2026-12-11T08:00:00+00:00",
  "recipient": { "id": "…" },
  "notifications": [
    {
      "event_type": "comments.mention",
      "title": "Ana vous a mentionné sur « Voyage »",
      "body": "Peux-tu vérifier les dates ?",
      "severity": "normal",
      "link": "https://notes.example.org/p/…",
      "page_id": "…",
      "workspace_id": "…",
      "created_at": "2026-12-11T07:59:58+00:00"
    }
  ]
}
```

- `kind` vaut `digest` quand plusieurs notifications partent ensemble (envoi horaire ou quotidien).
- `severity` vaut `low`, `normal`, `high` ou `urgent`.
- `link`, `page_id` et `workspace_id` valent `null` quand la notification ne concerne pas une page ; `link` vaut aussi `null` quand le serveur n'a pas d'adresse publique.
- Avec **Titre et lien seulement**, `body` est vide.
- `version` change seulement si le format change de façon incompatible.

Avec un secret, la requête porte un en-tête `X-Trameo-Signature: t=<heure>,v1=<signature>`. `<heure>` est une heure Unix en secondes ; `<signature>` est le HMAC-SHA256, en hexadécimal, de `<heure>.<corps>` avec le secret pour clé, où `<corps>` est le corps brut de la requête. Pour vérifier une requête, calculez la même valeur et comparez, et refusez les heures vieilles de plus de quelques minutes. En Python :

```python
import hashlib, hmac, time

def valid(secret: str, body: bytes, header: str) -> bool:
    fields = dict(part.split("=", 1) for part in header.split(","))
    signed = fields["t"].encode() + b"." + body
    expected = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    fresh = abs(time.time() - int(fields["t"])) < 300
    return fresh and hmac.compare_digest(expected, fields["v1"])
```

Le service destinataire doit répondre avec un statut `2xx`. Sinon la notification est réessayée, puis le canal est marqué en échec.

## Suivre des pages

Pour être averti quand quelqu'un d'autre modifie une page, ouvrez son menu **Actions sur la page** (**Actions sur le dossier** pour un dossier) et choisissez **Suivre**. Pour un dossier ou une page qui a des sous-pages, **Suivre avec ses sous-pages** couvre aussi toutes les pages en dessous. **Ne plus suivre** y met fin.

Une page sous une page suivie avec ses sous-pages, ou dans un espace de travail suivi, affiche **Suivie avec « … »** ou **Suivie avec l'espace de travail** dans son menu.

![Le menu de la page, avec Suivre](images/watch-page.png)

Une modification de son contenu, de son titre, de son icône, de ses propriétés ou de ses étiquettes, ou un déplacement, vous notifie sur la ligne **Pages suivies** de **Ce que vous recevez**. Tant que vous ne l'avez pas lue, les modifications suivantes de la même page pendant une heure mettent à jour cette notification au lieu d'en créer une nouvelle.

Dans votre compte, l'onglet **Notifications**, **Pages suivies** liste ce que vous suivez et permet de ne plus le suivre. **Suivre tout l'espace de travail « … »** couvre toutes les pages de l'espace de travail courant.

![La liste des pages suivies](images/watched-pages.png)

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
- Les services push et les webhooks de votre réseau local fonctionnent seulement si l'administrateur l'autorise.
- Les services push, les webhooks et les notifications sur les appareils sont indisponibles quand le serveur n'a pas de clé des secrets.
- Les notifications sur un appareil demandent que Trameo soit ouvert à une adresse sécurisée (https).
- Les courriels contiennent un lien vers la page seulement quand le serveur est réglé pour cela.
- Les notifications sont gardées 90 jours.
