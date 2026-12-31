# Assistant IA

Interrogez un modèle d'IA sur la page que vous lisez et ses sous-pages, ou sur tout l'espace : les résumer, y retrouver une information, préparer la suite. L'assistant peut aussi écrire une nouvelle page, retravailler votre texte ou dessiner une image, que vous relisez avant de la garder. Il fonctionne avec une clé d'API d'un fournisseur (Anthropic, OpenAI, Google Gemini, Mistral, DeepSeek) ou avec un modèle auto-hébergé. Pour utiliser plutôt Trameo depuis Claude, ChatGPT ou un autre assistant, voir [Connecter Claude, ChatGPT et d'autres outils d'IA](connect-ai-tools.md).

![L'assistant répond à une question sur une page](images/assistant.png)

## Interroger l'assistant

Sur une page, cliquez sur **Assistant** en haut à droite. Le panneau s'ouvre à droite de la page ; il remplace le panneau **Commentaires** s'il était ouvert.

Écrivez votre question, puis cliquez sur **Envoyer** ou appuyez sur <kbd>Entrée</kbd> (<kbd>Maj</kbd> + <kbd>Entrée</kbd> passe à la ligne). La réponse s'affiche au fil de son écriture ; **Arrêter** l'interrompt. L'assistant répond dans la langue de l'interface, sauf si vous lui demandez autre chose dans votre question.

Quand plusieurs clés sont utilisables, **Clé et modèle** choisit laquelle et quel modèle répondent ; **Automatique** suit l'ordre fixé par l'administrateur. Votre choix est gardé sur cet appareil.

## Ce qui est envoyé

Rien ne quitte Trameo avant que vous envoyiez une question. Au-dessus du champ de la question, une ligne indique ce qui partira avec elle, par exemple **Envoie : « Voyage à Lisbonne » et 2 sous-pages** : la question, la page où vous êtes et ses sous-pages, et les messages précédents de la conversation. Une page longue ou une page aux nombreuses sous-pages peut être coupée pour tenir dans ce que le modèle sait lire.

Quand l'administrateur a activé la recherche sémantique, la ligne mentionne aussi les **passages de l'espace** : les passages d'autres pages de l'espace les plus proches de votre question partent aussi (voir [Réponses sur tout l'espace](#réponses-sur-tout-lespace)). Quand les nouvelles pages de cet endroit sont créées à partir d'un modèle, la ligne le nomme, et il part aussi.

Pour vérifier chaque requête avant son départ, cochez **Confirmer chaque requête à l'assistant, avec les pages envoyées** dans **Mon compte** › **Assistant IA**. Chaque question affiche alors le fournisseur, le modèle et la liste des pages, et attend votre confirmation.

## Réponses sur tout l'espace

Quand l'administrateur a activé la recherche sémantique, l'assistant répond aussi à partir du reste de l'espace : demandez « comment résilier l'abonnement à la salle de sport ? » depuis n'importe quelle page, et il retrouve les passages qui en parlent, où qu'ils soient.

![Une réponse avec les pages dont elle provient](images/ai-sources.png)

- Sous la réponse, **Sources** liste les pages dont des passages ont été envoyés avec votre question ; cliquez sur l'une d'elles pour l'ouvrir.
- Dans sa réponse, l'assistant met un lien vers les pages qu'il a utilisées : cliquez sur un lien pour ouvrir la page.
- Seules les pages que vous pouvez lire sont utilisées. Les modèles et la corbeille sont laissés de côté.
- Les passages viennent uniquement de l'espace où vous êtes.

## Insérer une réponse dans la page

L'assistant du panneau ne modifie pas les pages lui-même, mais vous pouvez placer l'une de ses réponses dans la page où vous êtes : sous la réponse, cliquez sur **Insérer dans la page**. La réponse s'affiche dans la page comme une proposition :

- sur une page vide, à la place de son contenu ;
- sinon, sous le paragraphe où se trouvait votre curseur dans la page, ou à la fin de la page.

**Accepter** l'insère, et vous pouvez l'annuler comme toute modification ; **Rejeter** l'abandonne. Insérer une réponse n'envoie rien de plus à l'assistant et ne compte pas dans les quotas. Le bouton s'affiche quand vous pouvez modifier la page.

![Une réponse de l'assistant affichée dans la page comme une proposition](images/ai-insert.png)

Si vous demandez à l'assistant d'écrire ou de modifier la page, il vous indique **Insérer dans la page**, **Écrire avec l'assistant…** (page vide), `/assistant` et **Modifier avec l'assistant** (texte sélectionné). Si vous lui demandez une base de données, sa réponse montre la base qu'il propose : **Insérer dans la page** la crée (voir [Créer une base de données](#créer-une-base-de-données)).

## Conversations

Chaque question et sa réponse sont gardées dans une conversation que vous seul pouvez lire, ni le propriétaire de l'espace ni l'administrateur. Le menu en haut du panneau liste vos conversations dans cet espace et rouvre une conversation précédente ; **Nouvelle conversation** en commence une autre, et **Supprimer cette conversation** l'efface.

Les conversations sont effacées après une durée fixée par l'administrateur (12 mois s'il ne l'a pas changée).

## Écrire une page

L'assistant peut écrire une page à partir d'une demande : un plan, un brouillon, une liste, un résumé d'autres pages.

- Sur une page vide, cliquez sur **Écrire avec l'assistant…** sous le titre.
- Dans la barre latérale, ouvrez le menu d'une page et choisissez **Écrire une sous-page avec l'assistant…** : une nouvelle sous-page s'ouvre avec la demande.

Décrivez ce que la page doit contenir, puis cliquez sur **Écrire** (ou appuyez sur <kbd>Ctrl</kbd> + <kbd>Entrée</kbd>). Quand la page a une page parente, **Utiliser la page parente et ses sous-pages** les envoie aussi, pour que l'assistant s'en serve ; décochez-la pour n'envoyer que votre demande.

Quand le dossier ou la base de données de la page donne un modèle à ses nouvelles pages, la fenêtre nomme ce modèle : l'assistant écrit la page avec les titres et les sections de ce modèle, et remplit sa date, son heure, son titre et son auteur. Quand vous acceptez, la page prend aussi les propriétés, les tags et l'icône du modèle, comme si elle avait été créée à partir de lui.

![Écrire une page dans un dossier qui a un modèle](images/ai-write-template.png)

La proposition s'affiche sous le titre au fil de son écriture, mise en évidence ; **Arrêter** l'interrompt. Vous seul la voyez.

![Une page proposée par l'assistant, en attente d'acceptation](images/ai-write.png)

- **Accepter** place la proposition dans la page, en vrais blocs : titres, listes, tâches, tableaux. C'est votre propre modification, que vous pouvez annuler comme toute autre, et vous restez responsable du contenu.
- **Rejeter** l'abandonne, et la page reste telle quelle.

Écrire une page demande le droit de modifier les pages de l'espace, et une clé que vous pouvez y utiliser.

## Créer une base de données

Demandez une base de données à l'assistant, par exemple « une base pour suivre mes lectures : auteur, statut, note, date de fin », et il propose une vraie base de données Trameo plutôt qu'une page de texte.

- Sur une page vide, cliquez sur **Écrire avec l'assistant…**, ou choisissez **Écrire une sous-page avec l'assistant…** dans la barre latérale, et décrivez la base.
- Dans le panneau de l'assistant, demandez une base de données, puis cliquez sur **Insérer dans la page** sous la réponse.

La proposition montre le nom de la base, ses colonnes avec leur type, quelques lignes d'exemple quand elles sont utiles, et la vue à l'ouverture (un tableau, ou par exemple un kanban groupé par statut).

Il peut aussi proposer des [colonnes formule](databases.md#colonnes-formule) calculées à partir des autres colonnes, par exemple un « Total » égal au prix multiplié par le nombre de personnes : les lignes d'exemple montrent leurs résultats, ou **Erreur** quand une formule ne peut pas donner de valeur (survolez-la pour en lire la raison). Une fois créées, elles fonctionnent comme des formules saisies à la main.

![Une base de données proposée par l'assistant, en attente de création](images/ai-database.png)

- **Créer la base de données** la crée comme sous-page de la page, et l'affiche dans la page à l'endroit de la proposition. Ses lignes sont des pages comme celles de toute base : vous pouvez ensuite modifier ses colonnes, ses vues et ses lignes.
- **Rejeter** l'abandonne, et rien n'est créé.
- Sous une proposition écrite depuis **Écrire avec l'assistant…**, **Demander une modification…** donne une nouvelle version, par exemple « ajoute une colonne note de 1 à 5 » ou « sans lignes d'exemple ».

![La base de données créée par l'assistant, affichée dans la page](images/ai-database-created.png)

Limitations :

- L'assistant ne remplit ni les personnes ni les fichiers.
- Un kanban ou un calendrier ne peut pas être groupé par une colonne formule : la base s'ouvre alors en tableau.
- Il crée uniquement de nouvelles bases : il ne modifie pas une base existante.

## Modifier du texte

L'assistant peut aussi changer le texte d'une page : l'améliorer, le corriger, le raccourcir, le traduire, le transformer en liste ou en tableau.

- Sélectionnez un passage, puis cliquez sur **Modifier avec l'assistant** dans la barre de mise en forme.
- Pour toute la page, tapez `/assistant` et choisissez **Modifier la page avec l'assistant**, ou choisissez **Modifier la page avec l'assistant…** dans le menu de la page.

Choisissez une modification : **Améliorer la rédaction**, **Corriger l'orthographe et la grammaire**, **Raccourcir**, **Allonger**, **Ton plus soutenu**, **Ton plus familier**, **Traduire en anglais**, **Traduire en français**, **Transformer en liste**, **Transformer en tableau** ou **Structurer avec des titres**. Vous pouvez aussi décrire une autre modification avec vos mots, puis cliquer sur **Modifier**.

Le passage est barré et la proposition s'affiche juste après, au fil de son écriture. Vous seul la voyez.

![Un passage barré, suivi de la proposition de l'assistant](images/ai-edit.png)

- **Accepter** remplace le passage par la proposition, en une seule modification que vous pouvez annuler.
- **Rejeter** l'abandonne, et le texte reste tel quel.

Si le passage change avant que vous acceptiez, ici ou sur un autre appareil, la proposition ne peut plus être acceptée : **Redemander** envoie le texte actuel avec la même demande, ou **Rejeter** l'abandonne.

Modifier du texte demande le droit de modifier les pages de l'espace, et une clé que vous pouvez y utiliser.

## Lire une page dans une autre langue

Vous pouvez lire toute page à laquelle vous avez accès dans une autre langue. La page ne change pas, et personne d'autre ne voit votre choix.

1. Dans le menu **Actions sur la page**, choisissez **Traduire la page…**.
2. Choisissez la **Langue**, puis cliquez sur **Traduire**.

![Une page affichée dans une autre langue, sous le bandeau de la traduction](images/ai-translation.png)

La traduction prend la place de la page. Les liens, images, fichiers, tableaux, bases de données et mises en forme restent à leur place ; le code, les formules, les adresses et les noms des pages liées ne sont pas traduits. **Afficher l'original** revient à la page, où vous pouvez écrire.

- Les traductions sont conservées : rouvrir la même, pour vous ou pour une autre personne, n'envoie rien à un modèle. Les langues déjà traduites sont signalées dans la liste, et les personnes sans clé peuvent les ouvrir.
- Dès que le titre ou le contenu de la page change, ses traductions ne servent plus. Si l'une d'elles est à l'écran, Trameo indique que la page a changé et propose **Traduire à nouveau**.
- Une traduction ne s'affiche que complète : si le modèle échoue ou si vous l'arrêtez, rien n'est conservé.

Traduire demande le réseau et une clé que vous pouvez utiliser ici, et respecte les choix faits pour [tenir des dossiers et des pages à l'écart de l'IA](#tenir-des-dossiers-et-des-pages-à-lécart-de-lia).

## Affiner une proposition

Une page ou un texte proposé par l'assistant peut être corrigé avant que vous l'acceptiez, par exemple « la structure est bonne, mais ajoute une journée à la plage ».

1. Sous la proposition, écrivez la modification dans **Demander une modification…**.
2. Cliquez sur **Demander cette modification** (ou appuyez sur <kbd>Ctrl</kbd> + <kbd>Entrée</kbd>).

La nouvelle version s'écrit à la place de celle affichée, à partir de la dernière version : l'assistant garde ce que vous n'avez pas demandé de changer. Rien n'est placé dans la page entre-temps. Vous pouvez demander autant de modifications que vous voulez.

![Une deuxième version d'une proposition, avec le champ pour demander une autre modification](images/ai-refine.png)

- Les flèches à côté du compteur (par exemple 2/3) affichent à nouveau les versions précédentes.
- **Accepter** garde la version affichée.
- Si une modification échoue ou que vous l'arrêtez, les versions précédentes restent là.

Pour un passage modifié, le passage reste barré, et s'il change entre-temps, la proposition ne peut plus être acceptée ni affinée.

Chaque modification compte comme une nouvelle demande à l'assistant, dans l'utilisation et les quotas.

## Générer une image

L'assistant peut dessiner une image d'après une description et la placer dans la page.

1. Placez le curseur là où l'image doit aller, tapez `/ai-image` et choisissez **Générer une image avec l'assistant**.
2. Décrivez l'image, choisissez son format (**Carré**, **Paysage** ou **Portrait**), puis cliquez sur **Générer** (ou appuyez sur <kbd>Ctrl</kbd> + <kbd>Entrée</kbd>).

L'image s'affiche à l'endroit du curseur, comme proposition. Vous seul la voyez.

![Une image proposée par l'assistant, en attente d'acceptation](images/ai-image.png)

- **Accepter** place l'image dans la page, comme un bloc image ordinaire : vous pouvez la redimensionner, l'aligner ou la supprimer comme toute autre.
- **Rejeter** l'abandonne.

Seules les clés d'un fournisseur qui propose un modèle de génération d'images sont utilisables : OpenAI, Google Gemini, ou un modèle d'images auto-hébergé. Les modèles d'images d'une clé sont proposés dans le menu à côté de **Générer** ; le choix est mémorisé sur cet appareil.

Générer une image demande le droit de modifier les pages de l'espace, et une telle clé. L'image est un de vos fichiers : elle compte dans votre quota de stockage, quand votre serveur en fixe un.

L'assistant dessine aussi les couvertures des pages, des bases de données et de leurs lignes : voir [Titre, icône et couverture](pages.md#titre-icône-et-couverture).

## Outils d'autres services

Quand l'administrateur a déclaré des serveurs MCP (un agenda, un suivi de tickets, la domotique…) et qu'un propriétaire de l'espace les a choisis, l'assistant peut utiliser leurs outils pour répondre : consulter les prochains événements, créer un ticket… Chaque outil utilisé s'affiche au-dessus de la réponse, avec son résultat : **exécuté**, **en échec** ou **non exécuté**.

Un outil qui ne fait que lire, avec pour seules valeurs des nombres pris dans un intervalle restreint, des dates ou des choix fixés, s'exécute aussitôt. Tout autre montre d'abord ce qu'il s'apprête à faire, avec ses valeurs : cliquez sur **Exécuter** pour le laisser faire, ou sur **Ne pas exécuter** ; l'assistant poursuit alors sa réponse.

![Un outil qui attend une confirmation](images/ai-mcp-confirm.png)

Un propriétaire choisit les serveurs dans **Membres et réglages** › **Assistant IA**, sous **Outils de serveurs MCP**.

## Clés

L'assistant a besoin d'une clé. Il en existe trois sortes :

- **Clés personnelles** : vous seul pouvez les utiliser, dans tous les espaces que vous pouvez lire.
- **Clés de l'espace** : ajoutées par un propriétaire de l'espace, utilisées par les membres dont il choisit le rôle. Tous les propriétaires de l'espace les voient et peuvent les supprimer ; seul le propriétaire qui a ajouté une clé peut la modifier. Une clé n'est plus utilisée dès que la personne qui l'a ajoutée n'est plus propriétaire de l'espace.
- **Clés de l'instance** : ajoutées par l'administrateur, utilisables dans tous les espaces par les rôles qu'il choisit.

Quand aucune clé n'est utilisable, le panneau le signale : ajoutez votre propre clé, ou demandez au propriétaire de l'espace ou à l'administrateur.

### Ajouter une clé

Les clés personnelles sont dans **Mon compte** › **Assistant IA**, les clés de l'espace dans **Membres et réglages** › **Assistant IA** (propriétaires seulement).

![Ajouter une clé](images/ai-keys.png)

1. Cliquez sur **Ajouter une clé**.
2. Choisissez le **Fournisseur**. Pour un modèle auto-hébergé, choisissez **Modèle auto-hébergé** et donnez l'**URL du serveur**, une adresse compatible OpenAI qui doit être joignable depuis le serveur Trameo ; la **Clé d'API** est alors facultative.
3. Collez la **Clé d'API**, donnez un **Nom** à la clé et, pour une clé de l'espace, cochez **Qui peut l'utiliser**.
4. Cliquez sur **Ajouter la clé**. Trameo vérifie la clé auprès du fournisseur et liste ses modèles.

Une clé n'est plus jamais affichée une fois ajoutée : seuls ses quatre derniers caractères le sont. Chaque clé propose ensuite :

- **Modèle par défaut** : le modèle utilisé quand vous laissez le choix sur **Automatique**.
- **Qui peut l'utiliser** (clés de l'espace et de l'instance) : les rôles autorisés à l'utiliser.
- **Quota par personne** (clés de l'espace et de l'instance) : ce que chaque personne peut utiliser avec elle **par jour**, **par semaine** ou **par mois**, en jetons, en argent, ou les deux ; le premier atteint bloque. Les deux vides : pas de limite. Les requêtes à un modèle sans prix ne comptent qu'en jetons ; avec un quota en argent seulement, ces modèles ne sont pas proposés.
- **Lister à nouveau les modèles**, quand le fournisseur propose de nouveaux modèles.
- **Remplacer la clé**, par exemple quand le fournisseur vous en a donné une nouvelle.
- **Consommation** : les requêtes, les jetons, les images et leur coût sur les 30 derniers jours, par personne pour une clé de l'espace ou de l'instance. Les requêtes à un modèle sans prix ont un coût inconnu. Pour la clé de la recherche sémantique, **Indexation (recherche sémantique)** compte les pages envoyées pour être indexées.
- **Supprimer la clé**.

La consommation de toutes les clés que vous avez utilisées, quel que soit celui qui les a ajoutées, figure dans **Mon compte** › **Assistant IA**.

### Quotas

Quand une clé a un quota, ce qu'il vous reste s'affiche à côté d'elle dans le menu des clés et des modèles, par exemple « 12 000 jetons restants aujourd'hui » ou « 1,20 CHF restants ce mois-ci ». Le compteur repart au début de chaque jour, semaine (à partir du lundi) ou mois.

![Le quota d'une clé, en jetons et en argent par personne et par mois](images/ai-quota.png)

- Quand votre quota sur une clé est épuisé, l'assistant utilise la clé suivante que vous pouvez utiliser.
- Si vous avez choisi cette clé vous-même, la requête est refusée jusqu'à ce que le quota reparte ; le menu indique quand.
- Une requête commencée avant l'épuisement du quota va jusqu'au bout, même si elle le dépasse.
- Quand il reste peu de jetons sur une clé, les requêtes envoyées en même temps (depuis plusieurs onglets ou appareils) ne sont pas toutes acceptées : attendez la première réponse, puis redemandez.

### Consignes pour l'IA

Un propriétaire de l'espace peut choisir une page de l'espace comme **Consignes pour l'IA**, dans **Membres et réglages** › **Assistant IA**. Rédigez-la comme n'importe quelle page, pour l'IA : comment l'espace est organisé, où va chaque type de page, le format des pages, les modèles et propriétés à utiliser. L'assistant la suit quand il écrit ou propose du contenu, de même que les [outils d'IA connectés par MCP](api.md#outils-dia-mcp). Choisissez **Aucune consigne** pour ne plus l'utiliser. Seul un propriétaire choisit quelle page sert de consignes, mais toute personne qui peut modifier les pages de l'espace peut en changer le contenu.

Par exemple :

```markdown
## Structure

- Les comptes rendus de réunion vont sous **Réunions**, une page par réunion, intitulée `AAAA-MM-JJ Sujet`.
- Chaque projet a sa page sous **Projets** ; ses tâches vont dans la base **Tâches**.

## Format

- Commencer un compte rendu à partir du modèle **Réunion** ; remplir **Date** et **Participants**.
- Écrire les décisions sous le titre **Décisions**, les actions en tâches (`- [ ]`).
- Taguer les pages avec le nom de leur projet.
```

![La page de consignes pour l'IA d'un espace](images/ai-guidelines.png)

### Désactiver l'assistant dans un espace

Un propriétaire de l'espace peut cocher **Désactiver l'IA dans cet espace, quelle que soit la clé (personnelles comprises)** dans **Membres et réglages** › **Assistant IA**. Plus personne ne peut alors utiliser l'assistant dans cet espace.

### Tenir des dossiers et des pages à l'écart de l'IA

Toute personne qui peut modifier un dossier, une page ou une base de données peut choisir quels modèles peuvent la lire : ouvrez son menu **Actions sur le dossier**, **Actions sur la page** ou **Actions sur la base**, puis le sous-menu IA :

- **Tous les modèles** : par défaut.
- **Modèles locaux seulement** : seul un modèle auto-hébergé dont le serveur est sur la même machine que Trameo ou sur votre réseau local peut la lire. L'assistant n'y propose que de telles clés. Une conversation dans laquelle un modèle local a répondu ne peut ensuite être poursuivie qu'avec un modèle local. De même, dès qu'un modèle local a travaillé dans une automatisation, les étapes suivantes, et les automatisations que ses modifications déclenchent, ne peuvent utiliser que des modèles locaux. Une proposition écrite par un modèle local ne peut aussi être affinée qu'avec un modèle local.
- **Désactivée** : aucun modèle ne la lit, et l'assistant ne peut pas y être utilisé.

![Choisir quels modèles peuvent lire un dossier](images/ai-access.png)

Le choix s'applique à tout ce qu'il contient : ses sous-pages, les lignes d'une base de données, les passages de la recherche sémantique. Une sous-page peut être restreinte davantage, jamais moins : les choix que ses parents interdisent sont grisés, avec **Restreint par un dossier parent**. Une page déplacée ou copiée dans un autre espace garde l'accès qu'elle avait ; une page fusionnée avec une page plus restreinte prend la restriction de celle-ci.

Les pages que l'IA ne peut pas lire sont aussi écartées de ce qui part depuis d'autres pages (sous-pages, passages, modèles, consignes pour l'IA, listes de pages et tâches ouvertes, blocs synchronisés), et de ce qu'une [automatisation](automations.md) confie à l'IA.

## Pour l'administrateur

Les réglages de l'instance sont dans **Administration** › **Assistant IA** :

- **IA activée pour cette instance** : décochez-la pour désactiver l'assistant partout.
- **Ordre des clés** : quelle sorte de clé sert en premier quand plusieurs sont utilisables. Toutes les personnes qui ont ajouté une clé sont averties quand l'ordre change.
- **Les propriétaires d'espace peuvent donner une URL** et **Chaque personne peut donner une URL pour sa propre clé** : si les modèles auto-hébergés et autres adresses personnalisées sont permis pour les clés de l'espace et pour les clés personnelles.
- **Adresses privées autorisées** : les adresses de votre réseau que ces URL personnalisées peuvent utiliser, une par ligne ; les autres adresses privées sont refusées.
- **Modèle préféré de l'assistant** : le modèle utilisé quand une clé y donne accès.
- **Modèle préféré pour écrire des pages** : de même pour l'écriture de pages ; vide, le modèle préféré de l'assistant est utilisé.
- **Modèle préféré pour modifier du texte** : de même pour la modification de texte et la traduction des pages ; vide, le modèle préféré de l'assistant est utilisé.
- **Modèle préféré pour les images** : le modèle utilisé pour les images quand une clé y donne accès ; vide, le premier modèle d'images de la clé.
- Les modèles autorisés de chaque fournisseur, séparés par des virgules : laissez vide pour les autoriser tous.
- **Recherche sémantique** : choisissez un **Modèle d'embedding** parmi ceux des clés de l'instance pour trouver les pages par le sens dans la recherche et permettre à l'assistant de répondre à partir de tout l'espace. Le texte de chaque page des espaces où l'IA est active est alors envoyé au fournisseur de cette clé pour être indexé, puis tenu à jour ; la ligne en dessous indique combien de pages sont indexées et combien attendent. Changer de modèle réindexe toutes les pages ; **Aucun : pas de recherche sémantique** supprime l'index. **La recherche sémantique est active** la met en pause sans supprimer l'index. Pour une clé ajoutée avant, utilisez **Lister à nouveau les modèles** pour que ses modèles d'embedding apparaissent.
- **Prix** : la **Devise** des coûts et des quotas en argent, et le prix de chaque modèle, par million de jetons en **Entrée** et en **Sortie**, ou **Par image**. Trameo est livré avec une liste datée des prix publics des fournisseurs, en dollars américains : vérifiez-la, modifiez-la avec **Enregistrer les prix**, complétez-la avec **Ajouter un prix**. Un prix vaut aussi pour les versions de son modèle (`gpt-x` couvre `gpt-x-2026-01-01`). Avec une autre devise, seuls les prix que vous saisissez s'appliquent. **Rétablir les prix fournis avec Trameo** revient à la liste. Le coût de chaque requête est compté au moment où elle est faite : un changement de prix ultérieur ne le modifie pas.
- **Conserver les conversations de l'assistant (mois)** : 0 les garde pour toujours.
- **Clés de l'instance** : les clés que vous offrez à toute l'instance.
- **Serveurs MCP** : cliquez sur **Ajouter un serveur MCP**, donnez un **Nom**, l'**Adresse** de son point d'accès MCP et, s'il en demande un, un **En-tête** et sa **Valeur** (par exemple `Authorization` et `Bearer` suivi d'un jeton). Trameo s'y connecte et liste ses outils, chacun marqué **Lecture seule** ou **Demande confirmation**. La valeur de l'en-tête n'est plus jamais affichée.

![Les serveurs MCP de l'instance](images/ai-mcp-servers.png)

![Les prix des modèles](images/ai-prices.png)

## Limitations

- L'assistant a besoin du réseau, et le fournisseur ou le modèle auto-hébergé doit être joignable depuis le serveur Trameo.
- Sans recherche sémantique, l'assistant ne lit que la page où vous êtes et ses sous-pages, pas le reste de l'espace. Il ne lit jamais les fichiers et images joints.
- La recherche sémantique ne trouve que les passages les plus proches de la question : une réponse qui demande beaucoup de pages à la fois peut en manquer.
- La recherche sémantique demande un fournisseur qui propose des modèles d'embedding (OpenAI, Mistral, Google Gemini, Voyage AI ou un modèle auto-hébergé) : Anthropic et DeepSeek n'en proposent pas.
- Voyage AI ne sert qu'à la recherche sémantique : il ne peut être ajouté que comme clé de l'instance, et n'est jamais proposé pour les questions, la rédaction ou les images.
- La toute fin d'une très longue page n'est pas utilisée par la recherche sémantique.
- Avec un compte de fournisseur aux limites basses (un compte gratuit, par exemple), la première indexation peut prendre du temps.
- L'assistant modifie seulement du texte, des listes et des tableaux : un passage qui contient des fichiers, des images, des bases de données, des blocs synchronisés ou des mentions est refusé.
- Le contenu des bases de données affichées dans une page n'est pas traduit. Une page qui affiche un contenu que l'IA ne peut pas lire (un bloc synchronisé, un modèle de ligne) ne peut pas être traduite.
- Une traduction faite avec une clé personnelle à une adresse personnalisée ne s'affiche que pour la personne à qui est la clé, pas pour les autres.
- Les couleurs et surlignages du texte d'un passage modifié ne sont pas conservés.
- Les modèles d'images sont reconnus à leur nom : un modèle auto-hébergé dont le nom ne dit pas qu'il dessine n'est pas proposé pour les images.
- Anthropic, Mistral et DeepSeek ne génèrent pas d'images.
- Une réponse d'un fournisseur de plus de 32 Mio (60 Mio pour une image) est refusée.
- Une requête à un modèle sans prix ne compte qu'en jetons. Une image sans prix ne compte que les jetons indiqués par son fournisseur.
- Les périodes des quotas suivent l'heure UTC.
- Les clés personnelles n'ont pas de quota.
- Une proposition est perdue si vous quittez la page avant de l'accepter, avec toutes ses versions.
- Une image proposée ne peut pas être affinée : demandez une nouvelle image avec une autre description.
- Une clé ne peut plus être affichée une fois ajoutée : remplacez-la si vous l'avez perdue.
- L'assistant est indisponible tant que l'administrateur du serveur ne l'a pas configuré.
- Les outils des serveurs MCP ne servent qu'aux questions à l'assistant, pas pour écrire ou modifier des pages ni dans les automatisations.
- Un serveur MCP injoignable est laissé de côté pour la réponse ; l'assistant l'indique au-dessus.
- Un outil qui attend une confirmation est oublié au bout de 15 minutes.
- Seuls les serveurs MCP joignables en HTTP (Streamable HTTP) peuvent être déclarés.
