# Automatisations

Une automatisation travaille pour vous quand quelque chose se passe dans un espace : une page est créée dans un dossier, une propriété change, ou vous la démarrez vous-même. Elle exécute alors des étapes l'une après l'autre : créer une page à partir d'un modèle, insérer du contenu, définir des propriétés, cocher des tâches, ajouter des tags, déplacer une page, envoyer une notification.

Les propriétaires d'un espace voient et modifient toutes ses automatisations. Un propriétaire peut aussi permettre à un éditeur de **Gérer les automatisations** ([Espaces et partage](workspaces-and-sharing.md#membres-et-rôles)) : cet éditeur crée des automatisations, et exécute, modifie, met en pause et supprime celles dont il est l'auteur. Il voit les autres, mais pas leurs réglages ni leur journal, et ne peut pas les modifier.

![Permettre à un éditeur de gérer les automatisations](images/automation-managers.png)

## La liste

Ouvrez le menu de l'espace en haut de la barre latérale, puis **Membres et réglages**, puis l'onglet **Automatisations**.

![Les automatisations d'un espace](images/automations.png)

Chaque automatisation indique son déclencheur, son état et sa dernière exécution. Son menu propose :

- **Exécuter maintenant** : la démarre tout de suite, avec vous derrière l'exécution.
- **Modifier** et **Journal des exécutions**.
- **Mettre en pause** et **Reprendre**.
- **En devenir l'auteur** : l'automatisation agit alors avec vos droits quand personne n'est derrière une exécution.
- **Dupliquer** et **Supprimer**.

Une automatisation est **Suspendue** quand elle a échoué trop de fois de suite, quand elle a été démarrée trop souvent, ou quand son auteur ne peut plus la gérer (il est parti, a changé de rôle ou n'a plus **Gérer les automatisations**). La liste en donne la raison. **Reprendre** la relance ; pour un auteur parti, **En devenir l'auteur**.

## Construire une automatisation

**Nouvelle automatisation** ouvre l'éditeur.

![L'éditeur d'automatisation](images/automation-editor.png)

1. Donnez-lui un **Nom**.
2. Sous **Quand**, choisissez le **Déclencheur** :
   - **Exécution manuelle** : seul **Exécuter maintenant** la démarre.
   - **Page créée** : dans tout l'espace, ou **Dans le dossier** choisi, **Sous-dossiers compris** si vous le cochez.
   - **Propriété modifiée** : une **Propriété** d'une page ou d'une ligne de base, éventuellement seulement depuis une valeur (**Depuis**) ou vers une valeur (**À**) (sans tenir compte des majuscules). Les modèles ne démarrent jamais d'automatisation.
   - **Webhook entrant** : un autre service la démarre en appelant son URL secrète (voir [Démarrer depuis un autre service](#démarrer-depuis-un-autre-service)).
   - **Planification** : **Chaque** **Jour**, **Semaine** (un **Jour de la semaine**) ou **Mois** (un **Jour du mois**) à une **Heure**, ou selon une **Expression cron** (voir [Planifications et dates](#planifications-et-dates)).
   - **Date atteinte** : une **Propriété** date d'une page ou d'une ligne de base de données atteint un moment : **Le jour même**, ou quelques **Jours avant** ou **Jours après**, à une **Heure**.
3. Sous **Alors**, **Ajouter une étape** :
   - une action, avec ses réglages ;
   - **Condition (si / alors / sinon)** : les étapes sous **Alors** s'exécutent quand la condition est remplie, celles sous **Sinon** quand elle ne l'est pas. **Ajouter une condition** permet d'exiger **Toutes les conditions** ou **Au moins une des conditions**.
4. **Enregistrer**. Si quelqu'un d'autre a modifié l'automatisation depuis que vous l'avez ouverte, Trameo demande confirmation avant de remplacer sa version par la vôtre.

Les flèches montent ou descendent une étape ; la corbeille la retire.

### Variables

Le bouton en accolades à côté d'un texte insère une variable, remplacée quand l'étape s'exécute : les données du déclencheur (la page, son titre, la propriété et ses valeurs avant et après), ce qu'ont produit les étapes précédentes (comme la page qu'une étape a créée), la **Date du jour** et l'**Heure actuelle**. Par exemple, une étape qui crée une page donne `{{steps.create_page.page_id}}` aux étapes suivantes.

### Appeler un webhook

L'action **Appeler un webhook** envoie une requête HTTP à un service extérieur (n8n, Zapier, votre propre application…) :

- **URL** et **Méthode** (POST par défaut).
- **En-têtes** : un par ligne, `Nom: valeur`, par exemple une clé d'API.
- **Corps (JSON)** : ses valeurs peuvent contenir des variables, par exemple `{"title": "{{trigger.title}}"}`. Une valeur faite d'une seule variable garde son type (un nombre reste un nombre). Vide : le corps décrit l'exécution (l'automatisation, l'exécution, les données du déclencheur et ce qu'ont produit les étapes précédentes).
- **Secret de signature** : facultatif. Chaque requête est alors signée comme les [webhooks des notifications](notifications.md#webhooks), et le destinataire la vérifie de la même façon.

![Une étape qui appelle un webhook](images/automation-webhook.png)

Les étapes suivantes reçoivent le statut (`status`) et la réponse (`response`) de l'appel : `{{steps.<étape>.response.id}}` est le champ `id` d'une réponse JSON. Le journal des exécutions montre le statut HTTP de chaque appel. Un destinataire occupé ou injoignable est rappelé quelques fois ; une adresse du réseau local du serveur est refusée sauf si l'administrateur l'autorise.

### Exécuter un agent IA

L'action **Exécuter un agent IA** confie une tâche à l'IA et écrit sa réponse dans une page : un digest de la semaine, le résumé d'un dossier, la liste des tâches ouvertes…

- **Tâche** : ce que fait l'agent, comme vous le demanderiez à l'[assistant](ai-assistant.md). Les variables peuvent être utilisées.
- **Pages qu'il lit** : une page ou un dossier, avec ses sous-pages. Vide : l'agent ne lit aucune page.
- **Où il écrit** : **À la fin d'une page**, **À la place du contenu d'une page** ou **Dans une nouvelle page**. Pour une page, **La page** (vide : la page du déclencheur) ; pour une nouvelle page, son dossier, son modèle et son titre (les variables peuvent être utilisées, comme `{{date}}`).

![Une étape qui exécute un agent IA](images/automation-ai-agent.png)

La réponse est écrite telle quelle, sans relecture ; l'historique de la page la montre comme écrite par l'automatisation. L'agent utilise les clés d'IA et le quota de l'auteur de l'automatisation, et ne lit que ce que l'auteur peut lire. Quand elle agit pour quelqu'un d'autre — par exemple une personne qui clique sur son bouton — il ne lit que ce que l'auteur et cette personne peuvent lire tous les deux. Les étapes suivantes reçoivent la page (`page_id`) et la réponse (`text`) ; le journal des exécutions montre les jetons utilisés. Un fournisseur occupé ou injoignable est réessayé quelques fois.

### Planifications et dates

![Une automatisation qui s'exécute chaque lundi à 9:00](images/automation-schedule.png)

Une **Planification** ou une **Date atteinte** compte dans le **Fuseau horaire** du déclencheur, le vôtre par défaut. Sans **Heure**, une planification s'exécute à 9:00, et une date à l'heure qu'elle porte, ou à 9:00.

- Une planification s'exécute à chaque occurrence. Une occurrence manquée pendant que le serveur était arrêté s'exécute une fois à son redémarrage, quel que soit le nombre d'occurrences manquées.
- Une date atteinte démarre l'automatisation une fois par page ou par ligne. Si la date change, l'automatisation démarre de nouveau à la nouvelle date. L'exécution reçoit la page (`{{trigger.page_id}}`, `{{trigger.title}}`) et la date.
- Un jour du mois qu'un mois n'a pas (le 31 en avril) devient le dernier jour de ce mois.

Personne n'est à l'origine de ces exécutions : elles agissent avec les droits de l'auteur de l'automatisation.

### Démarrer depuis un autre service

Avec le déclencheur **Webhook entrant**, un autre service (un formulaire, un outil de supervision, un script…) démarre l'automatisation en envoyant une requête à son URL secrète.

![Une automatisation démarrée par un webhook entrant, avec son URL](images/automation-incoming-webhook.png)

1. Enregistrez l'automatisation, puis cliquez sur **Créer l'URL**. Copiez l'URL : elle n'est affichée qu'une fois. **Nouvelle URL** en crée une autre ; la précédente cesse de fonctionner.
2. L'autre service envoie une requête `POST` à cette URL, en général avec un corps JSON :

   ```bash
   curl -X POST "https://notes.example.org/api/v1/hooks/th_…" \
     -H "Content-Type: application/json" \
     -d '{"subject": "Plus de papier dans l'"'"'imprimante B2"}'
   ```

3. Le corps est disponible pour les étapes sous `{{trigger.body}}` : par exemple, une étape **Créer une page** avec le titre `Demande : {{trigger.body.subject}}`. Un corps de formulaire fonctionne aussi, et les paramètres de l'adresse sont dans `{{trigger.query}}`.

**Vérification** ajoute une seconde protection en plus de l'URL secrète :

- **Une signature du corps** : le service signe chaque requête avec le **Secret de signature**, comme les [webhooks des notifications](notifications.md#webhooks).
- **Un jeton d'API** : la requête porte `Authorization: Bearer <jeton>`, un [jeton d'API](getting-started.md#jetons-dapi) en écriture d'un membre qui peut modifier l'espace ; un jeton limité à certains espaces doit inclure celui-ci. Ce membre apparaît comme la personne à l'origine de l'exécution.

L'appel reçoit une réponse immédiate : `202` avec `"accepted": true` quand l'exécution démarre, ou `"accepted": false` et la raison (l'automatisation est en pause, ou s'est exécutée trop souvent). Une URL, une signature ou un jeton erronés sont refusés (`403`). Le corps est limité à 64 Ko. L'exécution agit avec les droits de l'auteur de l'automatisation, et apparaît dans le **Journal des exécutions**.

### Quand une étape échoue

**Ajouter une reprise sur erreur** sous une action, puis ajoutez les étapes qui s'exécutent **Si cette étape échoue** (par exemple une notification avec le **Message d'erreur**). L'exécution continue ensuite avec l'étape suivante. Sans reprise, l'exécution s'arrête là.

Une étape qui a échoué à cause du réseau ou du serveur est retentée quelques fois avant de compter comme échouée.

### Sans réseau

Chaque étape indique si elle peut s'exécuter **Aussi hors ligne** ou si elle a besoin du réseau (**En ligne seulement**). Quand une automatisation mélange les deux, **Sans réseau** permet de choisir si elle attend le réseau pour tout exécuter, ou si elle exécute sur l'appareil ce qui peut l'être.

Un bouton cliqué sans réseau exécute son automatisation sur votre appareil, si l'appareil a déjà affiché le bouton en ligne :

- Quand toutes les étapes peuvent s'exécuter hors ligne, toute l'exécution a lieu sur l'appareil. **Terminé** s'affiche comme d'habitude.
- Quand l'automatisation exécute sur l'appareil ce qui peut l'être, l'appareil exécute les étapes jusqu'à la première qui a besoin du réseau, et le bouton affiche **Se termine au retour du réseau**. Le serveur reprend à partir de cette étape quand l'appareil est de nouveau en ligne (par exemple, il envoie la notification sur la page que l'appareil a créée).
- Quand l'automatisation attend le réseau, rien ne s'exécute avant que l'appareil soit de nouveau en ligne ; le serveur l'exécute alors entièrement.

![Un bouton exécuté sans réseau, qui se termine au retour du réseau](images/automation-offline.png)

Chaque exécution est envoyée au serveur dès que l'appareil est de nouveau en ligne, et apparaît dans le **Journal des exécutions** avec l'appareil. Elle n'est jamais exécutée deux fois. Si le réseau est coupé pendant l'envoi d'un clic, le bouton indique que l'automatisation a peut-être été exécutée : vérifiez avant de cliquer à nouveau. Les automatisations démarrées par une modification (une page créée, une propriété modifiée) s'exécutent sur le serveur, dès que la modification lui parvient.

## Boutons

Un bloc **Bouton** (`/button` dans une page) exécute une automatisation quand on clique dessus.

![Un bouton dans une page, avec ses réglages](images/automation-button.png)

La roue dentée à côté du bouton ouvre ses réglages :

- **Libellé**, **Icône** et **Style** (**Plein** ou **Contour**). Sans libellé, le bouton affiche le nom de son automatisation.
- **Automatisation** : celle qu'il exécute. La choisir demande le réseau. Le propriétaire de l'espace peut choisir n'importe laquelle des automatisations lancées par une personne, et un membre qui gère ses propres automatisations l'une des siennes : **Exécution manuelle** et déclencheurs de page, pas les planifications, les dates ni les webhooks entrants.
- **Qui peut cliquer** : **Les éditeurs de la page** (par défaut), ou **Toute personne qui peut lire la page**.

L'exécution agit avec les droits de la personne qui clique, et la page est sa donnée de déclenchement. Après un clic, le bouton indique si l'exécution est en cours, faite ou en échec ; le propriétaire de l'espace a un lien vers le journal.

Un bouton est désactivé, avec la raison au survol, quand vous ne pouvez pas l'utiliser, quand son automatisation est en pause, suspendue ou supprimée, quand son automatisation est une planification, une date ou un webhook entrant, quand son automatisation doit être choisie de nouveau, ou, sans réseau, quand cet appareil ne l'a jamais affiché en ligne.

Une automatisation doit être choisie de nouveau dans les réglages de son bouton quand la personne qui l'a choisie ne la gère plus. Les boutons placés avant la version 0.4.3 fonctionnent jusqu'à la modification de leur automatisation : choisissez-la alors de nouveau, avec **Choisir de nouveau cette automatisation**. La copie d'un bouton dans une autre page, par exemple une page créée depuis un modèle, demande confirmation avant l'exécution et affiche le nom de l'automatisation. Avec **Choisir de nouveau cette automatisation** dans ses réglages, la copie ne demande plus. Un bouton demande aussi confirmation quand une automatisation qu'il lançait avant y est remise. Toute personne qui peut modifier la page d'un bouton peut changer son libellé, ou y remettre un bouton supprimé.

Dans un export Markdown, un bouton devient son libellé.

## Journal des exécutions

Le **Journal des exécutions** liste les dernières exécutions : leur résultat, ce qui les a démarrées, la personne derrière, l'appareil et leur durée. Cliquez sur une exécution pour voir chaque étape : si une condition était vraie ou fausse et quelle branche s'est exécutée, quelle étape a échoué et pourquoi. Un résultat trop long pour être gardé en entier est aussi signalé : les étapes suivantes n'en reçoivent qu'une partie, ou rien.

![Le journal des exécutions d'une automatisation](images/automation-runs.png)

## Pour qui agit une automatisation

Une exécution démarrée par une personne (à la main, avec **Exécuter maintenant**, ou par une modification qu'elle a faite) agit avec les droits de cette personne : elle ne peut pas modifier une page que cette personne ne peut pas modifier. L'historique de la page montre ses modifications comme faites par l'automatisation, déclenchée par cette personne.

La personne qui crée une automatisation ou la modifie en dernier en est l'auteur : les exécutions que personne ne démarre agissent avec ses droits.

Une automatisation ne modifie que des pages de son propre espace.

## Limites

- Un espace contient au plus 500 automatisations.
- Une automatisation ne se redémarre pas elle-même par ses propres modifications, et des automatisations qui se démarrent les unes les autres s'arrêtent au bout de quelques niveaux.
- Une automatisation exécutée trop souvent est refusée, puis suspendue : plus de 60 fois en une minute ou 1 000 fois en un jour, sauf autre réglage du serveur. **Date atteinte** fait exception : quand beaucoup de dates sont atteintes en même temps, les exécutions au-dessus de ces limites attendent, les dates les plus anciennes d'abord, et démarrent au fil des minutes ou des jours suivants. Les clics d'un bouton sont comptés pour chaque personne séparément : une personne qui clique beaucoup n'est pas refusée pour les autres et ne la suspend pas.
- Une exécution trop longue est arrêtée.
- Les exécutions sont conservées 90 jours.
- Un agent IA a besoin que l'IA soit configurée sur le serveur, avec une clé que la personne pour qui l'automatisation agit peut utiliser ; il ne s'exécute pas sur un appareil sans réseau.
- Une date atteinte il y a plus de deux jours ne démarre pas d'automatisation, sauf si elle attend à cause des limites ci-dessus. Une date en attente ne la démarre plus si elle est modifiée, si la page va à la corbeille, ou si l'automatisation est mise en pause ou modifiée entre-temps.
- Sur un appareil sans réseau, les étapes qui modifient une page existante attendent le serveur : son contenu (**Insérer du contenu**, **Cocher des tâches**), ses propriétés ou les valeurs d'une ligne de base de données (**Définir des propriétés**), ses tags (**Ajouter ou retirer des tags**) et son emplacement (**Déplacer une page**). De même pour les étapes qui ont besoin d'une page que l'appareil ne connaît pas encore. Créer une page s'exécute sur l'appareil.
- Une automatisation modifiée depuis que l'appareil l'a vue ne se poursuit pas sur le serveur : l'exécution s'arrête au retour du réseau.
- Une exécution dont les étapes faites sur l'appareil ne correspondent pas à l'automatisation ne se poursuit pas sur le serveur, pas plus qu'une exécution qui donne comme page créée une page créée par quelqu'un d'autre, ni une exécution commencée avant la dernière modification de l'automatisation. Les valeurs produites sur l'appareil ne servent jamais dans l'adresse ni dans les en-têtes de **Appeler un webhook**.
