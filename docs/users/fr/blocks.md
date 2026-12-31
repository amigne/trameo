# Blocs

Chaque bloc s'insère depuis le menu « / » ([L'éditeur](editor.md#le-menu---)). La commande à taper est indiquée pour chacun ; certains blocs se tapent aussi comme en Markdown.

Certains blocs affichent une barre d'outils tant que le curseur est dedans (tableaux, colonnes, onglets, code, encadrés).

## Texte et titres

| Bloc                      | Commande      | Ce que c'est                                         |
| ------------------------- | ------------- | ---------------------------------------------------- |
| **Texte**                 | `/text`       | Un simple paragraphe.                                |
| **Titre 1** à **Titre 6** | `/h1` … `/h6` | Des titres de section, du plus grand au plus petit.  |
| **Citation**              | `/quote`      | Une citation, mise à part du texte.                  |
| **Séparateur**            | `/divider`    | Une ligne horizontale entre deux parties de la page. |

## Listes

| Bloc                | Commande    |
| ------------------- | ----------- |
| **Liste à puces**   | `/bullet`   |
| **Liste numérotée** | `/numbered` |
| **Liste de tâches** | `/todo`     |

Les listes s'imbriquent : <kbd>Tab</kbd> décale un élément vers la droite, <kbd>Maj</kbd> + <kbd>Tab</kbd> le ramène.

### Tâches

Cliquez sur la case d'une tâche pour la cocher. Survolez une tâche et cliquez sur son bouton « ⋯ » (**Réglages de la tâche**) pour régler :

- son statut : **À faire**, **En cours**, **Faite** ou **Annulée** ;
- une **Échéance**, affichée en fin de tâche ;
- une **Personne** chargée de la tâche, par son nom.

## Encadrés

Un **Encadré** (`/callout`) met une information en valeur dans un cadre coloré. Tant que le curseur est dedans, **Réglages de l'encadré** permet de choisir :

- le ton : **Information**, **Astuce**, **Important**, **Attention**, **Danger**, **Réussite**, **Question**, **Bogue**, **Exemple** ou **Citation** ;
- une icône (un émoji) à la place de celle du ton ;
- un **Titre** ;
- **Repliable** : le contenu se replie sous le titre, et **Replié à l'ouverture de la page** le garde replié jusqu'à ce qu'on l'ouvre.

![Un encadré, et ses réglages](images/block-callout.png)

## Blocs repliables

Un **Bloc repliable** (`/toggle`) a un titre toujours visible et un contenu qui se replie. Cliquez sur la flèche pour l'ouvrir ou le fermer. Replier un bloc ne change que ce que vous voyez : les autres le voient toujours comme ils l'ont laissé.

![Un bloc dépliable](images/block-toggle.png)

## Blocs de code

Un bloc **Code** (`/code`, ou ` ``` ` en début de ligne) affiche du code avec coloration syntaxique. Un code très long est affiché sans couleurs. Tant que le curseur est dedans, sa barre d'outils propose :

- le langage (à chercher par son nom), ou **Texte brut** ;
- un titre (**Titre (facultatif)**) ;
- **Afficher les numéros de ligne** ou **Masquer les numéros de ligne** ;
- **Copier le code**.

![Un bloc de code et sa barre d'outils](images/block-code.png)

### Diagrammes Mermaid

Un **Diagramme Mermaid** (`/mermaid`) est un bloc de code en langage Mermaid : Trameo dessine le diagramme que décrit sa source (organigrammes, diagrammes de séquence, diagrammes de Gantt, camemberts et les autres types de diagrammes Mermaid). Un bloc de code dont le langage devient Mermaid devient aussi un diagramme, de même qu'un bloc de code Mermaid importé de Markdown ou de Notion.

Sa barre d'outils choisit ce que le bloc affiche : **Code**, **Diagramme** ou **Les deux** (le diagramme au-dessus de sa source). Le diagramme est redessiné au fil de la saisie et suit le thème clair ou sombre. Quand la source contient une erreur, le message indique sa ligne, et le dernier diagramme dessiné reste affiché.

Les liens et scripts écrits dans la source ne sont pas gardés dans le diagramme.

![Un diagramme Mermaid au-dessus de sa source](images/block-mermaid.png)

#### L'assistant de diagramme

Un nouveau diagramme ouvre l'**Assistant de diagramme**, qui écrit la source à votre place. Choisissez un type de diagramme : **Organigramme**, **Diagramme de séquence**, **Diagramme de Gantt**, **Carte mentale**, **Chronologie** ou **Camembert**. **Partir d'une source vide** et **Partir d'un exemple** quittent l'assistant pour écrire la source à la main.

Remplissez le formulaire : le diagramme est dessiné au fil de la saisie, sans les lignes encore vides. Dans un texte, <kbd>Entrée</kbd> ajoute une ligne dessous. Les boutons à côté d'une ligne la déplacent ou la retirent ; dans une carte mentale, deux autres changent son niveau. Une étape ajoutée à la fin d'un organigramme est reliée à la précédente. **Insérer le diagramme** place le résultat dans le bloc.

Pour modifier un diagramme ensuite, utilisez **Assistant de diagramme** dans la barre d'outils du bloc : le formulaire reprend le contenu de la source. Quand la source contient quelque chose que l'assistant ne connaît pas, comme un autre type de diagramme ou un commentaire, il le dit, et la source se modifie dans le bloc.

![L'assistant de diagramme, avec l'aperçu d'un organigramme](images/diagram-wizard.png)

## Formules

Les formules s'écrivent en LaTeX.

- **Formule** (`/math`, ou `$$` puis une espace) : une équation sur sa propre ligne. Une formule de plus de 5 000 caractères est affichée sous sa forme source.
- **Formule dans le texte** (`/math-inline`, ou `$x^2$` dans le texte) : une équation au fil d'une phrase.

Cliquez sur une formule pour la modifier. Dans une formule sur sa propre ligne, <kbd>Ctrl</kbd> + <kbd>Entrée</kbd> valide et <kbd>Échap</kbd> annule ; dans une formule dans le texte, <kbd>Entrée</kbd> valide.

![Une formule sur sa propre ligne](images/block-formula.png)

## Tableaux

Un **Tableau** (`/table`) contient des lignes et des colonnes ; chaque cellule peut contenir plusieurs blocs. Tant que le curseur est dans un tableau, sa barre d'outils propose :

- **Insérer une ligne au-dessus**, **Insérer une ligne en dessous**, **Insérer une colonne à gauche**, **Insérer une colonne à droite** ;
- **Supprimer la ligne**, **Supprimer la colonne**, **Supprimer le tableau** ;
- **Ligne d'en-tête** : la première ligne devient un en-tête ;
- **Fusionner ou séparer les cellules** d'une sélection ;
- **Couleur des cellules** : une couleur de fond pour les cellules sélectionnées.

Faites glisser le bord d'une colonne pour changer sa largeur. Faites glisser la poignée d'une ligne ou d'une colonne pour la déplacer, ou cliquez dessus pour la sélectionner.

![Un tableau et sa barre d'outils](images/block-table.png)

## Colonnes

**2 colonnes**, **3 colonnes** ou **4 colonnes** (`/columns2`, `/columns3`, `/columns4`) placent des blocs côte à côte. Tant que le curseur est dans une colonne, sa barre d'outils propose :

- **Ajouter une colonne à gauche**, **Ajouter une colonne à droite** (jusqu'à dix colonnes) ;
- **Supprimer la colonne et son contenu** ;
- **Largeurs égales** ;
- **Retirer les colonnes (garder le contenu)** : les blocs sont remis l'un sous l'autre.

Faites glisser l'espace entre deux colonnes pour changer leurs largeurs. Sur un écran étroit, les colonnes s'affichent l'une sous l'autre.

![Deux colonnes et leur barre d'outils](images/block-columns.png)

## Onglets

Des **Onglets** (`/tabs`) contiennent plusieurs volets, dont un seul est visible à la fois. Cliquez sur un onglet pour afficher son volet. Double-cliquez sur un onglet, ou appuyez sur <kbd>F2</kbd>, pour le renommer. Tant que le curseur est dans un volet, sa barre d'outils propose :

- **Ajouter un onglet après celui-ci** ;
- **Déplacer l'onglet vers la gauche**, **Déplacer l'onglet vers la droite** ;
- **Supprimer l'onglet et son contenu** ;
- **Retirer les onglets (garder le contenu)**.

L'onglet que vous ouvrez ne change que ce que vous voyez : chaque lecteur commence sur le premier onglet. À l'impression, tous les volets s'affichent avec leur titre.

![Des onglets et leur barre d'outils](images/block-tabs.png)

## Sommaire

Un **Sommaire** (`/toc`) liste les titres de la page, et reste à jour pendant que vous écrivez. Cliquez sur une entrée pour faire défiler jusqu'à son titre, dans la même page.

![Une table des matières](images/block-toc.png)

Le sommaire est présenté dans un cadre intitulé **Sommaire**. Quand la page a beaucoup de titres, le cadre en montre une dizaine et défile ; **Tout afficher** montre toute la liste, et **Afficher moins** rétablit le cadre réduit. Ce choix ne vaut que pour vous, pendant la lecture : la page s'ouvre toujours avec le cadre réduit. Les titres de niveau inférieur sont plus serrés. Quand vous faites défiler la page, le titre que vous lisez est mis en évidence dans la liste.

![Un long sommaire](images/block-toc-long.png)

Les exports et l'impression contiennent le sommaire complet.

## Listes de pages

Ces blocs affichent une liste qui reste à jour quand l'espace change :

- **Sous-pages** (`/subpages`) : les pages sous cette page, dans l'ordre de la barre latérale ;
- **Pages par tag ou propriété** (`/tagged`) : les pages qui ont un tag, ou une valeur d'une propriété **Sélection**, **Sélection multiple**, **Personne** ou **Case à cocher**, dans l'ordre de la barre latérale ;
- **Modifications récentes** (`/recent`) : les dernières pages modifiées, la plus récente d'abord ;
- **Tâches ouvertes** (`/open-tasks`) : les tâches ni cochées ni annulées, des pages modifiées le plus récemment d'abord, avec leur échéance et la page qui les contient.

Cliquez sur une page pour l'ouvrir. Les pages de la corbeille et les modèles ne sont pas listés.

La roue dentée de la liste ouvre ses réglages : le type de liste, puis **Pages sous** (**Cette page**, ou une autre page ou un dossier cherché par son titre) pour les sous-pages ; **Avec** (**Le tag**, ou une propriété) et le **Tag** ou la **Valeur** pour les pages par tag ou propriété ; **Nombre affiché** pour les modifications récentes et les tâches ouvertes ; et **Pages** (**Tout l'espace**, ou **Cette page et les pages en dessous**) pour les tâches ouvertes.

![Une liste de sous-pages et une liste de tâches ouvertes](images/block-page-lists.png)

Les exports, le PDF et l'impression contiennent la liste telle qu'elle est à ce moment, avec des liens vers les pages.

## Boutons

Un **Bouton** (`/button`) exécute une automatisation au clic. Voir [Boutons](automations.md#boutons).

![Un bouton](images/automation-button.png)

## Notes de bas de page

Une **Note de bas de page** (`/footnote`) ajoute un appel numéroté dans le texte. Cliquez dessus pour écrire le texte de la note. Les notes sont numérotées dans l'ordre de la page ; à l'impression et à l'export, elles sont réunies en fin de page.

## Dates

Une **Date** (`/date`) s'affiche dans le format de date propre à chaque lecteur. Vous pouvez aussi taper `@` suivi d'une date : **Aujourd'hui**, **Demain**, **Hier**, **Maintenant**, ou une date comme `3 sept`, `3/9` ou `2026-09-03`.

Cliquez sur une date pour la changer, ajouter une **Heure**, ou une **Date de fin** pour en faire une période. **Supprimer** l'enlève. Choisissez la date dans le calendrier, ou tapez-la : une date tapée est gardée quand vous appuyez sur Entrée ou quittez le champ.

![Modifier une date](images/block-date.png)

## Mentions de personnes

**Mentionner une personne** (`/mention`), ou tapez `@` dans le texte, puis choisissez un membre de l'espace. La mention affiche son nom actuel.

![Mentionner un membre](images/block-mention.png)

## Liens vers des pages

**Lien vers une page** (`/page-link`), ou tapez `[[` n'importe où dans le texte, même collé à un mot ou à une parenthèse, puis cherchez la page ou la base de données par son titre ou l'un de ses alias. Tapez `#` après le nom d'une page pour viser l'un de ses titres.

Sous chaque suggestion, le menu indique où se trouve la page : ses dossiers et pages parents, ou « Racine de l'espace ». Un chemin trop long est raccourci par le début ; survolez-le pour le lire en entier. Vous distinguez ainsi des pages qui portent le même titre. À correspondance égale, les pages les plus proches de celle que vous modifiez viennent en premier : ses sous-pages, sa page parente et ses voisines, puis les pages plus éloignées dans l'arbre. Les titres proposés après `#` indiquent de la même façon la page et son emplacement. Une base peut ne proposer qu'une partie de ses lignes, ou aucune ([Lignes proposées dans les liens](databases.md#lignes-proposées-dans-les-liens)).

![Le menu [[, avec l'emplacement de chaque page sous son titre](images/page-link-menu.png)

Le lien affiche toujours le titre actuel de la page ou de la base. Cliquez dessus pour l'ouvrir. Un lien vers une page à la corbeille, ou vers une page à laquelle vous n'avez pas accès, le signale.

Un clic droit sur le lien ouvre un menu : **Ouvrir**, **Ouvrir dans un nouvel onglet** (un onglet de Trameo) et **Copier le lien**. Au clavier, sélectionnez le lien avec les flèches, puis appuyez sur la touche <kbd>Menu</kbd> ou sur <kbd>Maj</kbd> + <kbd>F10</kbd>. <kbd>Maj</kbd> et un clic droit affiche plutôt le menu du navigateur. Un lien vers une page qui n'existe plus ne propose que **Copier le lien**.

## Médias et fichiers

| Bloc        | Commande | Ce qu'il affiche                                                    |
| ----------- | -------- | ------------------------------------------------------------------- |
| **Image**   | `/image` | L'image, avec une légende.                                          |
| **Vidéo**   | `/video` | Un lecteur vidéo, avec une légende.                                 |
| **Audio**   | `/audio` | Un lecteur audio, avec une légende.                                 |
| PDF         | `/pdf`   | Le document PDF, lisible dans la page.                              |
| **Fichier** | `/file`  | N'importe quel fichier, avec son nom, sa taille et **Télécharger**. |

Choisir l'un de ces blocs ouvre le sélecteur de fichiers de votre appareil. Vous pouvez aussi coller ou déposer des fichiers dans la page : chaque fichier devient le bloc qui lui convient.

Pour une image :

- faites glisser ses poignées latérales pour changer sa largeur ;
- choisissez **Aligner à gauche**, **Centrer** ou **Aligner à droite** ;
- ajoutez un **Texte alternatif** qui décrit l'image pour qui ne la voit pas.

Pendant l'envoi d'un fichier, le bloc affiche sa progression. Un fichier ajouté sans réseau attend sur votre appareil (« En attente du réseau · gardé sur cet appareil ») et part au retour de la connexion. **Ouvrir dans un nouvel onglet** affiche un fichier dans un onglet à part ; les applications pour Windows et Android l'enregistrent à la place.

## Blocs synchronisés

Un **Bloc synchronisé** (`/synced`) affiche le même contenu à plusieurs endroits, dans une page ou dans plusieurs. Le modifier à un endroit le change partout.

- Pour l'afficher à un autre endroit, cliquez sur **Copier et synchroniser** dans sa barre d'outils, puis collez où vous voulez.
- **Afficher les autres emplacements** liste les endroits où le bloc apparaît ; cliquez sur l'un d'eux pour ouvrir la page.
- **Détacher cette copie** transforme cette copie en blocs ordinaires ; les autres emplacements restent synchronisés.

Pour transformer des blocs existants en bloc synchronisé, sélectionnez-les (du texte du premier au texte du dernier, ou un bloc avec sa poignée « ⋮⋮ »), puis cliquez sur **Transformer en bloc synchronisé** dans la barre qui apparaît. Les blocs passent dans un nouveau bloc synchronisé, au même endroit. <kbd>Ctrl</kbd> + <kbd>Z</kbd> les remet comme avant.

![« Transformer en bloc synchronisé » dans la barre au-dessus d'un titre et de sa liste](images/turn-into-synced.png)

![Le bloc synchronisé obtenu, avec sa barre d'outils](images/synced-block.png)

## Vues d'une base de données

**Base de données** (`/database`) crée une nouvelle base dans la page ; **Vue d'une base de données** (`/linked-database`) affiche une base existante de l'espace. Les deux sont décrites dans [Bases de données](databases.md#une-base-dans-une-page).

![Une vue d'une base dans une page](images/linked-database.png)

## Contenu du modèle

Dans une ligne de base de données, **Contenu du modèle** (`/template-content`) affiche le modèle de la base rempli avec les valeurs de la ligne ; voir [Bases de données](databases.md#contenu-du-modèle-dans-les-lignes).

## Limitations

- On ne peut pas placer des colonnes dans des colonnes.
- Un bloc synchronisé ne peut pas s'afficher à l'intérieur de lui-même, ni dans un autre espace.
- Les autres emplacements d'un bloc synchronisé ne se listent pas hors ligne.
- Quand vous survolez le bloc ou le sélectionnez, une ligne sous lui indique qui l'a modifié en dernier et quand (la date complète au survol). Cette ligne n'apparaît ni en lecture seule ni à l'impression. Le modifier ne change pas la date de dernière modification des pages qui l'affichent.
- Le contenu d'un bloc synchronisé qu'aucune page n'affiche plus depuis 30 jours (corbeille comprise) est supprimé. Une copie qui revient plus tard, par une ancienne version d'une page par exemple, indique que son contenu a été supprimé.
- Les tâches ouvertes ne s'affichent que lorsque le serveur est joignable ; les autres listes fonctionnent aussi hors ligne.
- Les images que les navigateurs ne savent pas afficher (TIFF, HEIC…) sont ajoutées comme fichiers.
- Votre serveur peut fixer un quota de stockage pour les fichiers que chaque compte ajoute : au-delà, un nouveau fichier est refusé tant que vous n'en supprimez pas.
