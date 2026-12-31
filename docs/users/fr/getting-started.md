# Prise en main

## Se connecter

Ouvrez l'adresse de votre serveur Trameo dans un navigateur. Sur l'écran **Connexion**, saisissez votre **Adresse e-mail** et votre **Mot de passe**, puis cliquez sur **Se connecter**.

Si vous avez oublié votre mot de passe, demandez à l'administrateur de votre serveur Trameo : il peut le réinitialiser. Si l'écran de connexion indique que votre compte est désactivé, adressez-vous aussi à lui.

### Se connecter avec un mot de passe temporaire

Quand l'administrateur réinitialise votre mot de passe, il vous donne un mot de passe temporaire. Connectez-vous avec dans les 7 jours : l'écran **Choisir un nouveau mot de passe** s'affiche aussitôt. Saisissez de nouveau le **Mot de passe temporaire**, votre **Nouveau mot de passe** et le même une seconde fois dans **Confirmer le mot de passe**, puis cliquez sur **Changer le mot de passe** pour ouvrir Trameo. D'ici là, rien d'autre n'est possible avec ce compte.

![Choix d'un nouveau mot de passe après une connexion avec un mot de passe temporaire : la confirmation diffère](images/password-change.png)

Passé 7 jours, le mot de passe temporaire ne permet plus de se connecter : demandez-en un nouveau à l'administrateur.

### Créer son compte depuis une invitation

Pour rejoindre Trameo, il faut un lien d'invitation, envoyé par l'administrateur ou par un membre d'un espace partagé. Ouvrez le lien : l'écran **Rejoindre Trameo** indique qui vous invite, et dans quel espace le cas échéant. Remplissez **Votre nom**, **Adresse e-mail**, **Mot de passe** et **Confirmer le mot de passe**, puis cliquez sur **Créer mon compte**.

Un lien d'invitation ne sert qu'une fois et pour une durée limitée. S'il a déjà servi ou s'il a expiré, l'écran le signale : demandez-en un nouveau.

### Le tout premier compte

Sur un nouveau serveur qui n'a encore aucun compte, c'est l'écran **Créer le compte administrateur** qui s'affiche. Il demande le **Code de configuration** fourni par la personne qui a installé le serveur, puis votre nom, votre adresse et votre mot de passe, saisi deux fois. Ce compte administre le serveur.

### Saisir deux fois un nouveau mot de passe

Chaque fois que vous choisissez un nouveau mot de passe, saisissez-le deux fois : dans le champ du mot de passe, puis dans **Confirmer le mot de passe**. Tant que les deux diffèrent, le message _Les deux mots de passe sont différents._ s'affiche sous **Confirmer le mot de passe** et le formulaire ne peut pas être envoyé.

## Tour de l'interface

La fenêtre a deux parties : la barre latérale à gauche, et la page ouverte à droite.

![La barre latérale à gauche et une page ouverte à droite](images/interface.png)

### La barre latérale

De haut en bas :

- Le nom de l'espace. Cliquez dessus pour passer à un autre espace, ouvrir ses réglages, importer ou exporter des notes, ou créer un espace partagé.
- **Rechercher** (<kbd>Ctrl</kbd> + <kbd>K</kbd>, <kbd>⌘</kbd> + <kbd>K</kbd> sur Mac) trouve les pages par leur titre, leur contenu, leurs propriétés et leurs tags.
- **Accueil** ouvre la page d'accueil choisie par un propriétaire de l'espace ([Espaces et partage](workspaces-and-sharing.md)), sinon sa première page, ou propose d'en créer une s'il n'y en a pas.
- **Journal du jour** ouvre la page du jour dans votre espace personnel, et la crée si besoin.
- **Pages** : l'arbre de vos pages, dossiers et bases de données, suivi de **Nouvelle page**, **Nouveau dossier** et **Nouvelle base de données**.
- **Collections** et **Tags** : des listes de pages réunies par des règles ou par tag.
- **Propriétés** : les propriétés utilisées dans l'espace.
- **Modèles** : les pages dont de nouvelles pages peuvent partir.
- **Corbeille** : les éléments supprimés, qu'on peut restaurer. Leur nombre est affiché à côté.
- Le bouton du thème (**Thème : système**, **Thème : clair** ou **Thème : sombre**) : chaque clic passe au suivant. Le thème système suit le réglage de votre appareil.
- Votre nom : votre compte, et **Se déconnecter**.

Pour masquer la barre latérale, cliquez sur **Replier la barre latérale** en haut de celle-ci, ou appuyez sur <kbd>Ctrl</kbd> + <kbd>\\</kbd> (<kbd>⌘</kbd> + <kbd>\\</kbd> sur Mac). Faites-la revenir avec **Déplier la barre latérale** ou les mêmes touches.

Pour changer la largeur de la barre latérale, faites glisser son bord droit ; un double clic sur le bord revient à la largeur par défaut. Au clavier, placez le focus sur le bord (**Largeur de la barre latérale**) et appuyez sur <kbd>←</kbd> ou <kbd>→</kbd>. La largeur est conservée dans votre compte, sur tous vos appareils.

Sur un téléphone, la barre latérale est masquée : touchez **Déplier la barre latérale** en haut à gauche de la page pour l'ouvrir par-dessus la page. Elle se ferme quand vous ouvrez une page, ou quand vous touchez à côté.

### Le haut d'une page

- Le fil d'Ariane montre où se trouve la page ; chaque élément ouvre la page ou le dossier qu'il nomme.
- L'état de la synchronisation :
  - **Synchronisé** : tout est enregistré sur le serveur ;
  - **Synchronisation…** : des modifications sont en cours d'envoi ;
  - **Connexion…** : la connexion au serveur s'établit ;
  - **Hors ligne** : le serveur est injoignable. Vos modifications sont gardées sur votre appareil et envoyées au retour du réseau.
- **Actions sur la page** (le bouton « ⋯ ») : tout ce qu'on peut faire de la page.

## Onglets

Les onglets gardent plusieurs pages, dossiers et bases de données ouverts, de n'importe lequel de vos espaces, et permettent de passer de l'un à l'autre. La barre d'onglets se trouve au-dessus de la page.

- **Nouvel onglet** : le bouton « + » au bout de la barre d'onglets, ou <kbd>Alt</kbd> + <kbd>T</kbd>. Le nouvel onglet s'ouvre sur l'accueil de l'espace ; ouvrez-y ensuite une page comme d'habitude.
- **Ouvrir dans un nouvel onglet** : dans **Actions sur la page**, ou dans le menu d'une page dans l'arbre. Un clic avec le bouton du milieu sur une page de l'arbre, sur un lien vers une page ou sur un résultat de recherche fait de même, tout comme <kbd>Ctrl</kbd> + clic sur un lien vers une page et <kbd>Ctrl</kbd> + <kbd>Entrée</kbd> dans la recherche.
- Ouvrir une page depuis la barre latérale, la recherche ou un lien l'affiche dans l'onglet en cours.
- Pour changer d'onglet, cliquez sur un onglet, ou appuyez sur <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>→</kbd> ou <kbd>←</kbd> pour le suivant ou le précédent, et sur <kbd>Alt</kbd> + <kbd>1</kbd> à <kbd>8</kbd> pour un onglet donné (<kbd>Alt</kbd> + <kbd>9</kbd> : le dernier).
- Pour fermer un onglet : sa croix de l'onglet, un clic avec le bouton du milieu sur l'onglet, ou <kbd>Alt</kbd> + <kbd>W</kbd>.
- Quand les onglets ne tiennent pas tous dans la barre, une flèche apparaît à chaque bout qui en cache : cliquez dessus pour aller plus loin, ou gardez-la appuyée pour continuer à défiler. La molette de la souris au-dessus de la barre et le pavé tactile la font défiler aussi. L'onglet en cours est toujours amené à l'écran.
- Pour réordonner les onglets, faites glisser un onglet à sa nouvelle place ; tenu près d'un bout de la barre, il la fait défiler.
- Un onglet peut afficher une page d'un autre espace : le nom de cet espace s'affiche à côté du titre, et passer sur cet onglet fait aussi passer la barre latérale sur son espace.
- Chaque onglet a son propre historique : les flèches au début de la barre d'onglets reviennent en arrière ou vont en avant dans l'onglet. Un onglet que vous retrouvez montre sa page là où vous l'aviez laissée.
- Vos onglets sont gardés sur cet appareil : ils reviennent quand vous rechargez Trameo ou vous reconnectez. Avec Trameo ouvert dans plusieurs fenêtres du navigateur, chaque fenêtre a ses propres onglets, et ceux qui reviennent sont ceux de la dernière fenêtre utilisée. Se déconnecter les ferme.

Sur un écran étroit, le nombre d'onglets ouverts s'affiche en haut de la page : touchez-le pour voir la liste des onglets, passer sur l'un d'eux, en fermer un ou ouvrir un nouvel onglet.

![La barre d'onglets au-dessus d'une page, avec plusieurs onglets ouverts](images/tabs.png)

![La barre d'onglets avec plus d'onglets qu'elle ne peut en montrer, et une flèche à chaque bout](images/tabs-arrows.png)

Limites :

- Vous pouvez ouvrir jusqu'à 20 onglets à la fois.

## Votre compte

Cliquez sur votre nom en bas de la barre latérale, puis sur **Mon compte**. Les onglets de gauche sont regroupés en **Compte** (**Profil**, **Mot de passe**, **Appareils**, **Jetons d'API**, **Supprimer mon compte**) et **Préférences** (**Affichage**, **Notifications**, **Assistant IA**). Sur un écran étroit, choisissez l'onglet dans la liste en haut de la fenêtre.

### Profil et mot de passe

- **Nom affiché** (onglet **Profil**) : le nom que les autres voient (dans les mentions, dans les membres d'un espace). Cliquez sur **Enregistrer** après l'avoir changé.
- **Mot de passe** (onglet **Mot de passe**) : saisissez votre **Mot de passe actuel**, un **Nouveau mot de passe** d'au moins 8 caractères et le même une seconde fois dans **Confirmer le mot de passe**, puis cliquez sur **Changer le mot de passe**. Vos autres appareils sont déconnectés et vos jetons d'API révoqués, y compris ceux des applications Windows et Android.

### Appareils

L'onglet **Appareils** liste les appareils sur lesquels vous êtes connecté : le navigateur et le système de chacun, quand il s'est connecté et quand il a servi pour la dernière fois. **Cet appareil** signale celui que vous utilisez.

- Cliquez sur **Déconnecter** à côté d'un appareil que vous n'utilisez plus : il est déconnecté aussitôt, pages ouvertes comprises, et doit se reconnecter.
- **Déconnecter tous les autres appareils** déconnecte tous les appareils sauf celui-ci.

Pour déconnecter cet appareil, utilisez **Se déconnecter** dans le menu sous votre nom.

Un appareil qui ne sert pas pendant 30 jours est déconnecté de lui-même, et chaque appareil se reconnecte 90 jours après sa connexion, même s'il sert tous les jours.

![Les appareils sur lesquels le compte est connecté](images/account-devices.png)

### Jetons d'API

Un jeton permet à un script ou à une autre application d'utiliser Trameo en votre nom, sans votre mot de passe. Il n'a jamais plus de droits que vous : si vous quittez un espace, vos jetons le perdent aussi.

Dans l'onglet **Jetons d'API**, cliquez sur **Nouveau jeton**, puis choisissez :

- un **Nom**, pour vous rappeler à quoi sert le jeton ;
- l'**Accès** : **Lecture seule**, ou **Lecture et écriture** ;
- quand il **Expire après** : 7, 30 ou 90 jours, 1 an, ou **Sans expiration** ;
- les **Espaces** qu'il atteint : **Tous mes espaces, y compris les futurs**, ou **Seulement ces espaces :** ceux que vous cochez. Un jeton limité à certains espaces ne peut ni modifier vos réglages de notification, ni marquer vos notifications comme lues, ni gérer vos propres clés d'IA.

Cliquez sur **Créer le jeton**. Le jeton n'est affiché qu'une fois : cliquez sur **Copier**, gardez-le en lieu sûr, puis cliquez sur **Terminé**.

La liste montre chaque jeton avec la fin de sa valeur (`trm_…abcd`), son accès, ses espaces, son expiration et sa dernière utilisation. Cliquez sur **Révoquer** pour arrêter un jeton aussitôt.

Un jeton ne peut ni gérer les jetons, ni changer le mot de passe, ni déconnecter des appareils, ni supprimer le compte, ni administrer l'instance (comptes, réglages, clés de l'instance de l'assistant IA) : connectez-vous pour cela.

![Les jetons d'API du compte](images/account-tokens.png)

### Langue, région et formats

Dans l'onglet **Affichage** :

| Réglage                                                                             | Ce qu'il change                                                                                          |
| ----------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| **Langue et région**                                                                | La langue de l'interface, et les formats par défaut des dates, des heures et des nombres.                |
| **Fuseau horaire**                                                                  | Le fuseau dans lequel les heures s'affichent. Par défaut, celui du serveur.                              |
| **Format des dates**                                                                | L'apparence des dates dans les pages. Vous seul les voyez ainsi : chacun les lit dans son propre format. |
| **Dates proches en toutes lettres (« aujourd'hui », « demain », « dans 3 jours »)** | Affiche les dates proches en mots plutôt qu'en chiffres.                                                 |
| **Heure**                                                                           | Horloge sur 24 heures ou sur 12 heures, ou celle de la région.                                           |
| **Nombres**                                                                         | Les séparateurs décimal et des milliers, ou ceux de la région.                                           |

Les changements s'appliquent aussitôt, y compris aux pages ouvertes.

Sous ces réglages, **Largeur des nouvelles pages** offre un choix pour le **Journal**, un pour le **Scratchpad** et un pour la liste **À lire** : **Comme l'espace personnel** (par défaut), **Étroite**, **Large** ou **Pleine largeur**. Il s'applique aux pages créées à partir de là, sur tous vos appareils ([Largeur de la page](pages.md#largeur-de-la-page)).

![La largeur des nouvelles pages du journal, du scratchpad et de la liste « À lire »](images/account-page-width.png)

Les champs de date (propriétés de date, échéances, dates de révision…) suivent aussi ces réglages. Ils affichent la date dans votre **Format des dates** ; une date longue y est affichée au format moyen. Ils lisent une date tapée dans l'ordre de votre région (`26/12/2026` ou `12/26/2026`), avec le nom du mois (`26 déc. 2026`), ou sous la forme `2026-12-26` ; sans année, c'est le prochain jour de ce nom qui est pris. Une date tapée est gardée quand vous appuyez sur <kbd>Entrée</kbd> ou quittez le champ.

Le bouton calendrier à côté d'un champ ouvre un calendrier dans votre langue, dont les semaines commencent le premier jour de votre région. Les flèches passent d'un jour à l'autre, <kbd>Page préc.</kbd> et <kbd>Page suiv.</kbd> d'un mois à l'autre (avec <kbd>Maj</kbd>, d'une année à l'autre), <kbd>Entrée</kbd> choisit le jour et <kbd>Échap</kbd> ferme le calendrier. Les jours qui ne peuvent pas être choisis sont grisés.

![Un champ de date avec son calendrier](images/date-calendar.png)

### Supprimer votre compte

Dans l'onglet **Supprimer mon compte**, cliquez sur **Supprimer mon compte…**. Trameo indique d'abord ce qui va se passer :

- votre espace personnel est supprimé avec ses pages. Un administrateur peut encore le restaurer pendant 30 jours, puis il est effacé définitivement ;
- vous quittez les espaces partagés dont vous êtes membre.

Pour garder une copie de vos pages, cliquez sur **Exporter mon espace personnel** avant d'aller plus loin (voir [Exporter un espace entier](export.md#exporter-un-espace-entier)).

Saisissez votre **Mot de passe**, puis cliquez sur **Supprimer mon compte**. Vous êtes déconnecté sur tous vos appareils, et les copies gardées sur cet appareil sont effacées.

![Supprimer son propre compte](images/delete-account.png)

Votre compte ne peut pas être supprimé tant que :

- vous êtes seul propriétaire d'un espace partagé : nommez d'abord un autre membre propriétaire (voir [Membres et rôles](workspaces-and-sharing.md#membres-et-rôles)) ou supprimez l'espace (voir [Supprimer un espace partagé](workspaces-and-sharing.md#supprimer-un-espace-partagé)) ;
- vous êtes le seul administrateur du serveur : nommez d'abord un autre compte administrateur (voir [Comptes](administration.md#comptes)).

## Quand quelque chose ne s'affiche pas

Quand un bloc, une ligne de liste, une carte, un commentaire ou une notification ne peut pas s'afficher, un court message prend sa place, et le reste de la page et de la fenêtre continue de fonctionner. Pour un bloc, **Réessayer** l'affiche à nouveau ; toute modification du bloc aussi.

Quand une page entière ou la barre latérale ne peut pas s'afficher, son message donne l'erreur et **Réessayer**. Ouvrir une autre page réessaie aussi. Quand la fenêtre entière ne peut pas s'afficher, **Recharger** la recharge. Si cela se reproduit, donnez l'erreur avec la version de Trameo (voir [À propos de Trameo](#à-propos-de-trameo)) en signalant le problème.

## À propos de Trameo

Pour savoir quelle version de Trameo vous utilisez, cliquez sur votre nom en bas de la barre latérale, puis sur **À propos de Trameo**. La fenêtre indique la **Version** et, selon la façon dont le serveur a été installé, la **Date de compilation** ou le **Commit** dont elle est issue.

Dans les applications Windows et Android, la fenêtre a deux parties : **Application**, la version et la date de compilation de l'application sur votre appareil, et **Serveur**, la version du serveur auquel elle est connectée. Donnez les deux quand vous signalez un problème, car elles peuvent différer.

## Se déconnecter

Cliquez sur votre nom en bas de la barre latérale, puis sur **Se déconnecter**.

Vous êtes aussi déconnecté d'un appareil après 30 jours sans y utiliser Trameo, et dans tous les cas 90 jours après vous y être connecté : reconnectez-vous pour continuer.
