# Automatisations

Une automatisation travaille pour vous quand quelque chose se passe dans un espace : une page est créée dans un dossier, une propriété change, ou vous la démarrez vous-même. Elle exécute alors des étapes l'une après l'autre : créer une page à partir d'un modèle, insérer du contenu, définir des propriétés, cocher des tâches, ajouter des tags, déplacer une page, envoyer une notification.

Seul le propriétaire d'un espace voit et modifie ses automatisations.

## La liste

Ouvrez le menu de l'espace en haut de la barre latérale, puis **Membres et réglages**, puis l'onglet **Automatisations**.

![Les automatisations d'un espace](images/automations.png)

Chaque automatisation indique son déclencheur, son état et sa dernière exécution. Son menu propose :

- **Exécuter maintenant** : la démarre tout de suite, avec vous derrière l'exécution.
- **Modifier** et **Journal des exécutions**.
- **Mettre en pause** et **Reprendre**.
- **En devenir l'auteur** : l'automatisation agit alors avec vos droits quand personne n'est derrière une exécution.
- **Dupliquer** et **Supprimer**.

Une automatisation est **Suspendue** quand elle a échoué trop de fois de suite, quand elle a été démarrée trop souvent, ou quand son auteur ne peut plus gérer l'espace. La liste en donne la raison. **Reprendre** la relance ; pour un auteur parti, **En devenir l'auteur**.

## Construire une automatisation

**Nouvelle automatisation** ouvre l'éditeur.

![L'éditeur d'automatisation](images/automation-editor.png)

1. Donnez-lui un **Nom**.
2. Sous **Quand**, choisissez le **Déclencheur** :
   - **Exécution manuelle** : seul **Exécuter maintenant** la démarre.
   - **Page créée** : dans tout l'espace, ou **Dans le dossier** choisi, **Sous-dossiers compris** si vous le cochez.
   - **Propriété modifiée** : une **Propriété** d'une page ou d'une ligne de base, éventuellement seulement depuis une valeur (**Depuis**) ou vers une valeur (**À**) (sans tenir compte des majuscules). Les modèles ne démarrent jamais d'automatisation.
3. Sous **Alors**, **Ajouter une étape** :
   - une action, avec ses réglages ;
   - **Condition (si / alors / sinon)** : les étapes sous **Alors** s'exécutent quand la condition est remplie, celles sous **Sinon** quand elle ne l'est pas. **Ajouter une condition** permet d'exiger **Toutes les conditions** ou **Au moins une des conditions**.
4. **Enregistrer**.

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

### Quand une étape échoue

**Ajouter une reprise sur erreur** sous une action, puis ajoutez les étapes qui s'exécutent **Si cette étape échoue** (par exemple une notification avec le **Message d'erreur**). L'exécution continue ensuite avec l'étape suivante. Sans reprise, l'exécution s'arrête là.

Une étape qui a échoué à cause du réseau ou du serveur est retentée quelques fois avant de compter comme échouée.

### Sans réseau

Chaque étape indique si elle peut s'exécuter **Aussi hors ligne** ou si elle a besoin du réseau (**En ligne seulement**). Quand une automatisation mélange les deux, **Sans réseau** permet de choisir si elle attend le réseau pour tout exécuter, ou si elle exécute sur l'appareil ce qui peut l'être.

## Boutons

Un bloc **Bouton** (`/button` dans une page) exécute une automatisation quand on clique dessus.

![Un bouton dans une page, avec ses réglages](images/automation-button.png)

La roue dentée à côté du bouton ouvre ses réglages :

- **Libellé**, **Icône** et **Style** (**Plein** ou **Contour**). Sans libellé, le bouton affiche le nom de son automatisation.
- **Automatisation** : celle qu'il exécute. Seul le propriétaire de l'espace peut la choisir.
- **Qui peut cliquer** : **Les éditeurs de la page** (par défaut), ou **Toute personne qui peut lire la page**.

L'exécution agit avec les droits de la personne qui clique, et la page est sa donnée de déclenchement. Après un clic, le bouton indique si l'exécution est en cours, faite ou en échec ; le propriétaire de l'espace a un lien vers le journal.

Un bouton est désactivé, avec la raison au survol, quand vous ne pouvez pas l'utiliser, quand son automatisation est en pause, suspendue ou supprimée, ou sans réseau.

Dans un export Markdown, un bouton devient son libellé.

## Journal des exécutions

Le **Journal des exécutions** liste les dernières exécutions : leur résultat, ce qui les a démarrées, la personne derrière, l'appareil et leur durée. Cliquez sur une exécution pour voir chaque étape : si une condition était vraie ou fausse et quelle branche s'est exécutée, quelle étape a échoué et pourquoi.

![Le journal des exécutions d'une automatisation](images/automation-runs.png)

## Pour qui agit une automatisation

Une exécution démarrée par une personne (à la main, ou par une modification qu'elle a faite) agit avec les droits de cette personne : elle ne peut pas modifier une page que cette personne ne peut pas modifier. L'historique de la page montre ses modifications comme faites par l'automatisation, déclenchée par cette personne.

## Limites

- Une automatisation ne se redémarre pas elle-même par ses propres modifications, et des automatisations qui se démarrent les unes les autres s'arrêtent au bout de quelques niveaux.
- Une automatisation exécutée trop souvent est refusée, puis suspendue.
- Une exécution trop longue est arrêtée.
- Les exécutions sont conservées 90 jours.
- Pour l'instant, les automatisations ne s'exécutent que sur le serveur.
