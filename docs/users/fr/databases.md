# Bases de données

Une base de données est un tableau de pages : chaque ligne est une page, avec son propre contenu, et les colonnes sont ses propriétés. Une base peut s'afficher en tableau, en liste, en kanban, en galerie, en calendrier ou fiche par fiche.

## Créer une base de données

- En bas de l'arbre, cliquez sur **Nouvelle base de données**.
- Dans le menu d'une page ou d'un dossier de l'arbre, choisissez **Ajouter une base de données**.
- Dans une page, insérez un bloc **Base de données** (`/database`) : la nouvelle base s'affiche dans la page.

Une base a un titre, une icône, une couverture et une description, comme une page ([Pages](pages.md#titre-icône-et-couverture)). Ses lignes n'apparaissent pas dans l'arbre de la barre latérale : elles s'affichent dans la base.

## Lignes

- **Nouvelle ligne**, sous le tableau, ajoute une ligne ; saisissez son nom dans la colonne **Nom**.
- **Nouvelle ligne en page**, dans **Actions sur la base** (« ⋯ » en haut à droite), ajoute une ligne et l'ouvre comme une page.
- **Ouvrir** ouvre la ligne comme une page. La page d'une ligne est une page ordinaire : elle a un contenu, et les colonnes de la base y apparaissent comme ses propriétés.
- **Mettre à la corbeille** supprime la ligne. Une ligne sans nom, sans valeur et sans rien dans sa page est supprimée définitivement, avec **Annuler** pendant quelques secondes ; de même pour une base sans titre, sans ligne et sans colonne ni vue ajoutée ([Éléments vides](pages.md#éléments-vides)).

Ces deux boutons apparaissent par-dessus la fin du nom d'une ligne quand vous pointez le bord droit de sa cellule, ou quand vous les atteignez avec <kbd>Tab</kbd>. Sur un écran tactile, touchez le bouton « ⋯ » au bout de la cellule pour les afficher.

Cochez les cases à gauche de plusieurs lignes (ou **Sélectionner toutes les lignes**) pour agir sur elles ensemble : **Déplacer…**, **Corbeille** ou **Annuler la sélection**.

### Faire entrer des pages dans une base

Déplacez une page dans une base, en la faisant glisser dans l'arbre ou avec **Déplacer vers…** : elle devient une ligne. Sortie de la base, une ligne redevient une page ordinaire. Ses valeurs la suivent :

- une propriété est associée à la colonne du même nom ;
- pour une valeur sans correspondance, choisissez de **Créer la colonne « … »** (ou la propriété de l'espace) ou d'**Abandonner la valeur** ;
- une colonne obligatoire sans valeur est signalée avant que vous ne confirmiez.

Seules les pages peuvent devenir des lignes : les dossiers et les bases restent en dehors.

## Colonnes

Cliquez sur **Ajouter une colonne** (le « + » au bout de l'en-tête) pour ajouter une colonne : une propriété de l'espace, ou une nouvelle avec son type ([Propriétés](organize/properties.md#types-de-propriétés)). Faites glisser le bord d'un en-tête pour changer la largeur de sa colonne. Dans une colonne plus étroite que son nom, le nom est coupé : pointez-le pour le lire en entier. Faites glisser l'en-tête lui-même pour déplacer sa colonne : l'ordre est enregistré pour la vue actuelle, et la colonne **Nom** reste la première.

Cliquez sur le nom d'une colonne pour ouvrir son menu :

- **Renommer** ;
- **Obligatoire** : une ligne sans valeur dans cette colonne est signalée (« Valeur obligatoire manquante ») ;
- **Une seule personne**, pour une colonne personne ;
- **Une seule page**, **Lie à**, **Filtrer les lignes proposées…** et **Afficher dans la base liée**, pour une colonne relation ([Pages d'une relation](organize/properties.md#pages-dune-relation), [Colonnes relation inverse](#colonnes-relation-inverse)) ;
- **Format : Nombre** (ou le format actuel), pour une colonne nombre ;
- **Masquer dans cette vue** ;
- **Déplacer à gauche** et **Déplacer à droite**, dans la vue actuelle ;
- **Dans les pages des lignes : toujours** (ou le réglage actuel) : si la colonne s'affiche dans les propriétés des pages des lignes, **Toujours afficher**, **Afficher si remplie** ou **Masquer**. La page d'une ligne peut toujours afficher ses colonnes masquées à la demande ;
- **Modifier la formule…**, pour une colonne formule, et **Modifier l'agrégation…**, pour une colonne agrégation ;
- **Supprimer la propriété…**.

![Ajouter une colonne](images/database-add-column.png)

### Colonnes formule

Une colonne **Formule** calcule sa valeur à partir des autres colonnes de chaque ligne. Choisissez le type **Formule** en ajoutant la colonne, puis **Modifier la formule…** dans son menu. La fenêtre liste les colonnes et les fonctions : cliquez sur l'une d'elles pour l'insérer. La formule est vérifiée pendant la frappe, et **Enregistrer** est possible dès qu'elle peut être lue.

![La formule d'une colonne](images/formula.png)

![Une colonne formule dans un tableau](images/database-formula.png)

Une colonne se lit avec `prop("Nom de la colonne")`. Les formules utilisent des nombres (`2.5`), des textes entre guillemets droits (`"texte"`), `true` (vrai) et `false` (faux), et ces opérateurs :

- `+`, `-`, `*`, `/`, `%` (reste), `^` (puissance) ; `+` avec un texte met les valeurs bout à bout en texte ;
- `==`, `!=`, `<`, `<=`, `>`, `>=` ;
- `and` (et), `or` (ou), `not` (non), et les parenthèses.

Les noms des fonctions, des unités et des opérateurs s'écrivent en anglais.

| Fonction                         | Donne                                                                     | Exemple                                     |
| -------------------------------- | ------------------------------------------------------------------------- | ------------------------------------------- |
| `if(condition, then, otherwise)` | `then` si la condition est vraie, `otherwise` sinon                       | `if(prop("Done"), "✓", "")`                 |
| `empty(value)`                   | vrai si la valeur est vide                                                | `empty(prop("Due"))`                        |
| `abs`, `floor`, `ceil`, `sqrt`   | valeur absolue, arrondi inférieur, arrondi supérieur, racine carrée       | `ceil(prop("Hours"))`                       |
| `round(number, digits)`          | arrondi, à `digits` décimales (0 si absent)                               | `round(prop("Cost") / 3, 2)`                |
| `min(…)`, `max(…)`               | plus petit ou plus grand nombre, valeurs vides ignorées                   | `max(prop("A"), prop("B"))`                 |
| `toNumber(value)`                | un texte ou un vrai/faux en nombre (vide si le texte n'est pas un nombre) | `toNumber("3,5")`                           |
| `length(text)`                   | nombre de caractères                                                      | `length(prop("Name"))`                      |
| `upper`, `lower`, `trim`         | texte en majuscules, en minuscules, sans espaces autour                   | `upper(prop("Code"))`                       |
| `contains(text, part)`           | vrai si le texte contient la partie                                       | `contains(prop("Tags"), "urgent")`          |
| `replace(text, search, by)`      | chaque `search` remplacé par `by`                                         | `replace(prop("Ref"), "-", "")`             |
| `concat(…)`                      | les valeurs mises bout à bout en un texte                                 | `concat(prop("First"), " ", prop("Last"))`  |
| `slice(text, start, end)`        | caractères de `start` (0 est le premier) jusqu'à `end` exclu              | `slice(prop("Name"), 0, 3)`                 |
| `toText(value)`                  | une valeur en texte                                                       | `toText(prop("Cost"))`                      |
| `title()`                        | le titre de la page                                                       | `title() + " (" + prop("Status") + ")"`     |
| `today()`, `now()`               | la date du jour ; la date et l'heure actuelles                            | `prop("Due") < today()`                     |
| `date(text)`                     | une date écrite `2027-05-11` (ou `2027-05-11T09:30Z`)                     | `date("2027-01-01")`                        |
| `dateAdd(date, number, unit)`    | la date décalée d'un nombre d'unités                                      | `dateAdd(prop("Day"), 2, "weeks")`          |
| `dateBetween(date, other, unit)` | unités entières de `other` à `date`                                       | `dateBetween(prop("Due"), today(), "days")` |
| `year`, `month`, `day`           | année, mois (1 à 12), jour du mois d'une date                             | `year(prop("Day"))`                         |

Les unités de dates sont `"minutes"`, `"hours"` (heures), `"days"` (jours), `"weeks"` (semaines), `"months"` (mois) et `"years"` (années). Une colonne sélection ou personne donne ses noms en texte, séparés par des virgules, et une colonne relation les titres de ses pages ; une case à cocher donne vrai ou faux.

Une valeur vide reste vide dans un calcul (`prop("Coût") * 2` est vide sans coût), compte comme un texte vide dans un texte et comme faux dans une condition.

Les valeurs d'une colonne formule ne se saisissent pas : elles suivent la ligne. Elles se trient et se filtrent comme un nombre, un texte, une date ou une case à cocher, selon ce que donne la formule. Quand une formule ne peut pas donner de valeur pour une ligne (un texte là où un nombre est attendu, une division par zéro…), la cellule affiche **Erreur** : survolez-la pour en lire la raison.

Renommer une colonne met à jour les formules qui l'utilisent.

### Colonnes relation inverse

Une colonne relation qui lie aux lignes d'une autre base peut montrer son autre côté dans cette base : dans le menu de la colonne relation, cliquez sur **Afficher dans la base liée**. Une colonne **Relation inverse** apparaît dans l'autre base : chaque ligne y liste les lignes qui la lient. Cliquez sur une ligne pour l'ouvrir. Cliquez de nouveau sur **Afficher dans la base liée** pour retirer la colonne.

![Le menu d'une colonne relation](images/relation-reverse-menu.png)

![Une colonne relation inverse, dans la base liée](images/database-reverse-relation.png)

La colonne porte le nom de la base de la relation ; quand cette base y montre plusieurs de ses relations, le nom de la relation suit entre parenthèses. Elle suit les renommages, et disparaît quand la relation est supprimée ou lie à une autre base. Les lignes dans la corbeille ne sont pas listées.

Une colonne relation inverse se filtre et se trie comme une relation, et s'exporte avec les titres des lignes. Elle ne se modifie pas : les liens se changent dans la colonne relation.

### Colonnes agrégation

Une colonne agrégation calcule une valeur sur les lignes liées par une colonne relation : le coût total des activités d'un voyage, ou la date de la première. Ajoutez une colonne de type **Agrégation**, puis choisissez :

- la **Relation** : une colonne relation qui lie aux lignes d'une autre base, ou une colonne relation inverse ;
- la **Colonne** de la base liée à lire ;
- la **Fonction** : **Tout compter**, **Compter les remplies**, **Compter les vides**, **Compter les valeurs uniques**, **Pourcentage coché** et **Pourcentage non coché** (une colonne case à cocher), **Somme** et **Moyenne** (une colonne nombre), **Minimum** et **Maximum** (une colonne nombre ou date), **De la plus ancienne à la plus récente** (une colonne date), ou **Liste des valeurs** (10 000 caractères au plus).

**Modifier l'agrégation…**, dans le menu de la colonne, change ces choix. Le résultat se met à jour quand les lignes liées changent. Il se trie et se filtre comme un nombre, une date ou un texte, selon la fonction, et les formules peuvent le lire. Quand une agrégation ne peut pas être calculée (sa relation ou sa colonne a été supprimée, la fonction ne s'applique pas à la colonne, ou elle lit une autre agrégation), ses cellules affichent **Erreur** : survolez-la pour en voir la raison.

![Une colonne agrégation](images/database-rollup.png)

## Vues

Les onglets au-dessus des lignes sont les vues de la base. Chaque vue a son type, ses filtres, ses tris et ses colonnes affichées. Cliquez sur **Ajouter une vue** (« + ») et choisissez son type : **Tableau**, **Liste**, **Kanban**, **Galerie**, **Calendrier**, **Fiche** ou **Graphique**.

Cliquez sur l'onglet de la vue actuelle pour **Renommer la vue**, **Dupliquer la vue** ou **Supprimer la vue**. La dernière vue ouverte se rouvre la fois suivante sur cet appareil.

### Filtres, tris et colonnes d'une vue

- **Filtrer** : **Ajouter un filtre** pour n'afficher que les lignes qui remplissent toutes les conditions ([Propriétés](organize/properties.md#filtres)). Une ligne que vous ajoutez reste visible jusqu'à ce que les filtres changent.
- **Trier** : **Ajouter un tri** sur une colonne, **Croissant** ou **Décroissant**. Une colonne sélection se trie par le nom de ses options, dans l'ordre alphabétique. Avec plusieurs tris, le premier décide d'abord. Sans tri, les lignes gardent l'ordre de la base.
- **Colonnes** : cochez les **Colonnes affichées**, et montez ou descendez une colonne avec les flèches à côté de son nom. L'ordre des colonnes sert aussi à la liste, au kanban, à la galerie et à la fiche de cette vue.

![La liste Colonnes d'une vue, avec les flèches qui déplacent une colonne](images/database-columns.png)

### Tableau

Des lignes et des colonnes, avec les valeurs modifiées dans leurs cellules.

![Une base de données affichée en tableau](images/database-table.png)

### Liste

Une ligne de texte par ligne de la base, avec ses colonnes affichées.

![Une base affichée en liste](images/database-list.png)

### Kanban

Des cartes en couloirs, un par option d'une colonne **Sélection** ou **Personne** (choisie dans **Regrouper par**), plus un couloir pour les lignes sans valeur. Faites glisser une carte dans un autre couloir pour changer sa valeur. **Nouvelle carte** ajoute une ligne dans un couloir.

![La même base affichée en kanban, regroupée par statut](images/database-kanban.png)

### Galerie

Une carte par ligne, avec la couverture de sa page, ou à défaut la première image d'une colonne **Fichiers**.

![Une base affichée en galerie](images/database-gallery.png)

### Calendrier

Les lignes placées sur les jours d'un mois, selon une colonne **Date** (choisie dans **Date**). **Mois précédent**, **Mois suivant** et **Aujourd'hui** déplacent dans le temps. Faites glisser une ligne sur un autre jour pour changer sa date ; le « + » d'un jour ajoute une ligne à ce jour. Les lignes sans date sont comptées sous le calendrier.

![Une base affichée sur un calendrier](images/database-calendar.png)

### Fiche

Une ligne à la fois, sous forme de formulaire : son nom, puis ses colonnes affichées, avec les valeurs modifiables sur place. <kbd>Tab</kbd> passe au champ suivant, <kbd>Maj</kbd> + <kbd>Tab</kbd> au précédent.

- **Première fiche**, **Fiche précédente**, **Fiche suivante** et **Dernière fiche** passent d'une ligne à l'autre, dans l'ordre de la vue ; la position (« 3 / 12 ») s'affiche entre ces boutons.
- Saisissez un numéro dans la position pour aller directement à cette fiche.
- **Ouvrir en page** ouvre la ligne affichée. Quand la page a du contenu, un aperçu s'affiche sous la fiche.
- **Nouvelle ligne** ajoute une ligne et l'affiche, prête à être nommée.

![Une base affichée fiche par fiche](images/database-record.png)

### Graphique

Les lignes de la vue, filtres appliqués, dessinées en un graphique qui suit les données quand elles changent. Choisissez au-dessus :

- **Graphique** : **Barres**, **Lignes**, **Secteurs** ou **Chiffre clé** (un seul nombre, pour les tableaux de bord) ;
- **Regrouper par** : une colonne **Sélection**, **Sélection multiple**, **Personne**, **Case à cocher** ou **Date**. Une colonne date est regroupée **Par jour**, **Par semaine**, **Par mois** ou **Par année** (dans **Période**), y compris les périodes sans ligne. Une ligne avec plusieurs options ou personnes compte dans chacune ; les lignes sans valeur forment leur propre groupe ;
- **Répartir par** (barres et lignes) : une deuxième colonne, dont les valeurs s'empilent sur les barres, ou forment chacune une ligne ;
- **Mesure** : le **Nombre de lignes**, ou la **Somme**, la **Moyenne**, le **Minimum** ou le **Maximum** d'une colonne **Nombre** (dans **De**) ;
- **Horizontal** pour les barres, **Rempli** pour les lignes, **Anneau** pour les secteurs.

Les couleurs sont celles des options de la colonne, quand elle en a. Survolez une barre, un point ou un secteur pour lire sa valeur.

![Une base affichée en graphique](images/database-chart.png)

Un tableau de bord est une page qui réunit plusieurs graphiques : ajoutez-y un bloc **Graphique** pour chacun.

## Modèles de lignes

À côté de **Nouvelle ligne**, le menu **Modèles de ligne** liste les modèles de la base :

- choisissez-en un pour ajouter une ligne créée depuis lui ;
- **Nouveau modèle de ligne** en crée un ;
- **Modèle des nouvelles lignes** choisit le modèle dont part chaque nouvelle ligne, ou **Aucun** ;
- **Gérer les modèles** liste chaque modèle, pour le **Modifier** (il s'ouvre comme une page), le **Renommer…**, le **Dupliquer** dans la base, ou le **Supprimer**.

Un modèle de ligne se modifie comme une page ; il donne aux nouvelles lignes son contenu et ses valeurs. Voir aussi [Modèles](templates.md), où les modèles de ligne de chaque base sont aussi listés.

Un modèle supprimé va dans la corbeille ; les lignes déjà créées à partir de lui gardent leur contenu et leurs valeurs. Quand c'est le **Modèle des nouvelles lignes** ou le **Contenu du modèle dans les lignes**, Trameo demande d'abord : le **Modèle des nouvelles lignes** revient à **Aucun**, et les lignes cessent d'afficher le **Contenu du modèle** jusqu'à ce que le modèle soit restauré depuis la corbeille.

![Gérer un modèle de ligne](images/row-templates-manage.png)

![Les modèles de lignes d'une base](images/row-templates.png)

## Contenu du modèle dans les lignes

Un modèle de ligne peut aussi s'afficher dans chaque ligne, rempli avec les valeurs de la ligne : une configuration, une fiche ou un résumé écrit une fois et tenu à jour dans chaque ligne.

1. Créez un modèle de ligne (**Modèles de ligne** › **Nouveau modèle de ligne**) et écrivez son contenu avec des variables :
   - `{{Name}}` : le nom de la ligne ;
   - `{{date}}` : le jour où la ligne a été créée ;
   - `{{author}}` : qui a créé la ligne ;
   - `{{prop:Colonne}}` : la valeur d'une colonne, par exemple `{{prop:Adresse IP}}`.
2. Dans le menu **Modèles de ligne**, sous **Contenu du modèle dans les lignes**, choisissez le modèle.

Chaque nouvelle ligne commence alors par un bloc **Contenu du modèle** qui affiche le modèle rempli avec ses valeurs. Pour les lignes déjà présentes, cliquez sur **Ajouter le bloc à toutes les lignes** dans le même menu, ou insérez le bloc dans une ligne avec `/template-content`.

![Une ligne qui affiche le contenu du modèle de sa base](images/database-template-content.png)

Le bloc est en lecture seule et toujours à jour : un changement de valeur, du nom de la ligne ou du modèle s'affiche aussitôt, sur tous les appareils. Le reste de la page se modifie comme d'habitude. Le bloc se déplace ou se supprime comme n'importe quel bloc.

- Le nom d'une colonne s'écrit tel qu'il s'affiche, avec ses espaces et ses accents ; majuscules et minuscules sont indifférentes. Renommer une colonne renomme ses variables dans le modèle.
- Une variable qui nomme une colonne inexistante reste telle quelle, et le bloc la signale sous son contenu.
- Les valeurs s'affichent en texte : le nom des options, des personnes et des pages, les dates sous la forme `2026-12-13` (heures en UTC), une case à cocher en ✓ ou ✗.
- Le contenu du modèle fait partie de la page partout : recherche, exports, PDF et assistant.
- Hors d'une ligne d'une base qui affiche un contenu de modèle, par exemple une fois la page sortie de la base, le bloc l'indique et n'affiche rien.

## Une base dans une page

- **Base de données** (`/database`) crée une nouvelle base et l'affiche dans la page.
- **Vue d'une base de données** (`/linked-database`) affiche une base existante de l'espace : cherchez-la, puis choisissez-la.
- **Graphique** (`/chart`) affiche une base existante en [graphique](#graphique) : choisissez la base, puis les réglages du graphique. Le bloc a ses propres filtres, comme toute vue du bloc (voir plus bas).

Juste après l'insertion d'une **Vue d'une base de données** ou d'un **Graphique**, le curseur est dans le champ **Rechercher une base** : tapez quelques lettres, parcourez les résultats avec les touches ↑ et ↓, puis appuyez sur <kbd>Entrée</kbd> pour choisir celui en surbrillance. <kbd>Échap</kbd> quitte le bloc sans choisir. Vous pouvez toujours choisir un résultat à la souris.

La base s'affiche avec ses vues, ou celles du bloc (voir plus bas), et se modifie là comme sur sa propre page. Dans une page que vous pouvez seulement lire, vous pouvez quand même changer de vue, sans que ce choix soit enregistré.

![Une vue d'une base dans une page](images/linked-database.png)

### Vues du bloc

Une **Vue d'une base de données** a ses propres vues : ses onglets, dispositions, filtres, tris, regroupement, et colonnes masquées ou ordonnées appartiennent au bloc. Elle commence avec une copie de la première vue de la base. Les modifier ne change ni les vues de la base ni celles des autres blocs, et inversement. Les lignes, les valeurs et les colonnes restent celles de la base. Les vues du bloc sont gardées avec la page : elles la suivent quand elle est dupliquée. Quiconque peut modifier la page peut les changer, même s'il peut seulement lire la base.

Le bouton **Vues du bloc**, à côté du titre de la base, propose :

- **Vues de ce bloc** ou **Vues de la base**, les vues affichées. Un bloc créé avec **Base de données** affiche d'abord les vues de la base. Les vues du bloc sont gardées quand il affiche celles de la base ;
- **Copier une vue de la base**, qui ajoute au bloc une copie de l'une de ses vues ;
- **Enregistrer la vue dans la base**, qui ajoute aux vues de la base une copie de la vue affichée.

![Les vues d'un bloc base de données](images/block-views.png)

## Largeur d'une base

Dans **Actions sur la base**, **Largeur de la page** règle la largeur de la base affichée sur sa propre page, pour toutes ses vues : **Étroite**, **Large** (par défaut) ou **Pleine largeur**. Le choix est enregistré avec la base, pour tout le monde.

## Lignes proposées dans les liens

Quand vous liez une page avec `[[`, ou dans une relation vers **N'importe quelle page**, les lignes des bases sont proposées avec les autres pages. Pour en proposer moins, choisissez **Lignes proposées dans les liens…** dans **Actions sur la base** :

- ajoutez des filtres, avec les mêmes conditions que ceux d'une vue : seules les lignes qui les remplissent tous sont proposées. La fenêtre indique combien ;
- ou cochez **Ne proposer aucune ligne**. Les filtres sont gardés pour plus tard.

![Les lignes d'une base proposées dans les liens](images/rows-offered-in-links.png)

Une ligne écartée n'est jamais proposée, même si vous tapez son titre exact. La base elle-même l'est toujours. Le choix est enregistré avec la base, pour tous ceux qui lient ses lignes.

Il ne change que ce qui est proposé : les liens et les relations déjà créés montrent toujours la ligne, la recherche la trouve et les vues l'affichent. Une relation vers cette base suit plutôt son propre filtre ([Pages d'une relation](organize/properties.md#pages-dune-relation)).

## Dupliquer une base

Dans **Actions sur la base**, ou dans le menu de la base dans l'arbre :

- **Dupliquer sans les lignes** copie les colonnes, les vues et les modèles de lignes, sans aucune ligne ;
- **Dupliquer avec les lignes** copie aussi les lignes, avec leurs valeurs et leur contenu.

La copie, intitulée « <nom> (copie) », se place juste après l'original et s'ouvre. Quand la base n'a aucune ligne, le menu ne propose que **Dupliquer**.

## Importer un fichier CSV

Un fichier CSV, que tout tableur sait enregistrer, devient une base de données, ou ajoute des lignes à une base. Sa première ligne nomme les colonnes, et chacune des autres devient une ligne de la base.

1. Pour une nouvelle base, cliquez sur le nom de l'espace en haut de la barre latérale, puis sur **Importer un fichier CSV…**. Pour ajouter des lignes à une base, ouvrez-la et choisissez **Importer un fichier CSV…** dans **Actions sur la base**.
2. Cliquez sur **Choisir un fichier…**.
3. Vérifiez la fenêtre : le nom de la base, et la destination de chaque colonne du fichier.
4. Cliquez sur **Importer**.

![Importer un fichier CSV dans une nouvelle base](images/import-csv.png)

- Le **Séparateur** et l'**Encodage** sont reconnus. Si les colonnes sont coupées au mauvais endroit, ou si les accents s'affichent mal, choisissez-en d'autres.
- Trameo propose un type pour chaque colonne : nombre, date, sélection, lien… Choisissez-en un autre, **Nom de la ligne**, ou **Ne pas importer**.
- Dans une base existante, une colonne du fichier va par défaut dans la colonne du même nom. Vous pouvez en choisir une autre, ou créer une nouvelle colonne.
- Les valeurs qui ne conviennent pas au type de leur colonne sont comptées sous elle avant l'import.

Les nombres et les dates sont lus de la même façon dans toute une colonne : `03/04/2026` est le 3 avril si une autre date de la colonne ne peut se lire qu'avec le jour en premier. Quand rien ne tranche, ce sont votre [région et vos formats](getting-started.md#langue-région-et-formats) qui décident. Les codes qui commencent par des zéros, comme les codes postaux, restent des textes.

Les personnes sont retrouvées par leur nom parmi les membres de l'espace, et les pages d'une relation par leur titre.

## Exporter une base

**Exporter en CSV**, dans **Actions sur la base**, télécharge la base en fichier CSV : le nom de chaque ligne, puis ses colonnes, dans l'ordre de la base.

Un texte qui commence par `=`, `+`, `-` ou `@` reçoit une apostrophe devant lui : un tableur l'affiche comme du texte au lieu de l'exécuter comme une formule. Les nombres restent des nombres.

## Limitations

- Un import CSV prend 5 000 lignes et 20 Mo au maximum. Il ne fait qu'ajouter des lignes : il ne met jamais à jour celles de la base. Les lignes ajoutées ne prennent pas le modèle de ligne par défaut. Il ne remplit ni les colonnes de fichiers, ni celles que Trameo calcule.
- Un kanban ne regroupe les lignes que par une colonne sélection ou personne ; une ligne avec plusieurs personnes va dans le couloir de la première. Glisser sa carte dans un autre couloir remplace cette personne et garde les autres ; la glisser dans le couloir des lignes sans valeur retire tout le monde.
- Le calendrier a besoin d'une colonne date.
- Dans une fiche, l'aperçu de la page est en lecture seule et n'affiche pas les bases de données qu'elle contient.
- L'export CSV contient les valeurs des lignes, pas leur contenu.
- Une formule ne lit que les colonnes de sa propre base. Dans les exports, `today()` et `now()` sont le jour et l'heure du serveur, en UTC.
- Les résultats des formules ne sont pas trouvés par la recherche.
- Une formule ne peut pas construire un texte de plus de 100 000 caractères : la cellule affiche alors une erreur.
- Les formules d'une vue ont une limite pour toutes ses lignes ensemble : au-delà, les cellules des lignes restantes affichent la même erreur, ces lignes comptent comme vides pour un filtre sur ces formules (**est vide** et **n'est pas** les gardent), et une agrégation affiche **Erreur** dans les lignes qui leur sont liées. Seuls des textes très longs, ou des dizaines de milliers de lignes avec beaucoup de formules, l'atteignent.
- Une colonne relation inverse est en lecture seule, et ne s'affiche pas tant que la base de sa relation n'est pas disponible sur l'appareil.
- Une relation qui lie à n'importe quelle page n'a pas de colonne inverse.
- Une agrégation ne peut lire ni une autre agrégation, ni une formule qui en lit une. Elle ne s'affiche pas tant que la base liée n'est pas disponible sur l'appareil.
