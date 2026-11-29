# ADR 0006 — Comptes, sessions et droits par espace

- **Statut** : accepté
- **Date** : 2026-11-29

## Contexte

Jusqu'à l'étape 5, quiconque atteignait le serveur pouvait lire et modifier toutes les pages. Il faut des comptes avant d'exposer une instance. Quatre questions se posent :

1. Comment crée-t-on le premier compte sans laisser l'instance au premier venu ?
2. Comment s'authentifie le navigateur, y compris sur la connexion de synchro ?
3. Qui peut lire ou modifier un document Yjs, sachant qu'une page peut être créée hors ligne, avant que le serveur connaisse l'arbre qui la contient ?
4. Que deviennent les données créées avant les comptes ?

## Décision

**Premier compte par code de configuration.** Tant qu'aucun compte n'existe, le serveur émet à chaque démarrage un code à usage unique de 16 caractères et l'écrit dans son journal. L'écran de configuration le demande. `trameo setup-code` en émet un nouveau. Seul celui qui a accès à la machine peut donc créer l'administrateur.

**Session par cookie.**

- Le jeton du cookie `trameo_session` est aléatoire (256 bits) ; la base n'en garde que l'empreinte SHA-256.
- Le cookie est `HttpOnly`, `SameSite=Lax`, et `Secure` en HTTPS.
- Une session expire après 30 jours sans activité, et chaque visite la prolonge.
- Les mots de passe sont hachés avec Argon2id (paramètres de la RFC 9106).
- Les échecs de connexion sont limités à 10 par quart d'heure, par adresse IP et par compte.
- Les requêtes de modification et les connexions WebSocket venues d'une autre origine (en-tête `Origin`) sont refusées.

**Comptes par invitation.** Un administrateur crée un lien d'invitation à usage unique, valable 7 jours, éventuellement lié à une adresse et à un espace partagé. Chaque compte reçoit un espace personnel. Le propriétaire d'un espace partagé y ajoute directement les comptes existants.

**Droits par espace, avec la table d'ACL générique.** Une adhésion est une entrée `acl_entries` (ressource `workspace`, principal `user`, rôle). Les rôles sont des ensembles d'actions :

| Rôle        | Lire | Commenter | Modifier | Gérer les membres |
| ----------- | :--: | :-------: | :------: | :---------------: |
| `owner`     |  ✓   |     ✓     |    ✓     |         ✓         |
| `editor`    |  ✓   |     ✓     |    ✓     |                   |
| `commenter` |  ✓   |     ✓     |          |                   |
| `viewer`    |  ✓   |           |          |                   |

**Contrôle sur la synchro, document par document.**

- Le document racine `space-<id>` suit le rôle sur l'espace.
- Le document d'une page suit le rôle sur l'espace qui la contient. On trouve cet espace dans la projection de l'arbre, ou dans l'arbre en mémoire si la page vient d'être créée.
- Une page qu'aucun arbre accessible ne contient encore reste **en attente** : elle a peut-être été créée hors ligne, et l'arbre qui la contient arrive juste après. Le serveur réévalue ces abonnements après chaque mise à jour et chaque projection.
- Un refus ne ferme pas la connexion, qui porte d'autres documents. Le client reçoit un message `AUTH` (celui de `y-protocols`) : `read` pour un document inaccessible, `write` pour un document en lecture seule. Une mise à jour refusée n'est ni appliquée ni relayée.
- Quand les droits d'un compte changent, ou quand sa session se ferme, ses connexions de synchro sont fermées (code 4409) : elles se reconnectent et se réautorisent. Sans session valide, la connexion est fermée avec le code 4401 et le client cesse de réessayer.

**Reprise des données existantes.** Les espaces sans membre (créés avant les comptes) reviennent au premier administrateur. Le plus ancien devient son espace personnel.

## Conséquences

- Une instance peut être exposée sur Internet, derrière le TLS de Caddy.
- Le rôle lu en base est gardé 30 secondes en mémoire, parce que la synchro vérifie le droit d'écriture à chaque frappe. Un changement de droits fait sur le même processus s'applique tout de suite ; sur une autre instance de l'API, il peut attendre ce délai.
- Les données locales du navigateur sont rangées par compte (`trameo:<compte>:<document>`) et effacées à la déconnexion.
- Pas de récupération de mot de passe par e-mail en V1 : l'administrateur de la machine utilise `trameo reset-password <adresse>`.
- Les groupes (phase 2) et les restrictions par page (phase 3) s'ajoutent comme de nouvelles entrées de la même table, sans migration.

## Options écartées

- **Premier visiteur administrateur**, sans code. C'est plus simple, mais une instance fraîchement exposée appartiendrait à qui arrive le premier.
- **Jetons porteurs (JWT) dans le stockage local.** Ils sont lisibles par tout script de la page et on ne peut pas les révoquer sans liste noire. Le cookie `HttpOnly` avec session en base est plus simple et plus sûr pour une application web. Les jetons personnels viendront pour l'API publique et les clients natifs.
- **Fermer la connexion à chaque refus.** Un seul document refusé couperait la synchro de tous les autres, et le client se reconnecterait en boucle.
