# L'éditeur

Le contenu d'une page est fait de blocs : paragraphes, titres, listes, images, tableaux… Les modifications sont enregistrées au fil de la frappe, il n'y a pas de bouton pour enregistrer.

## Écrire

Cliquez dans la page et tapez. <kbd>Entrée</kbd> commence un nouveau paragraphe ; <kbd>Maj</kbd> + <kbd>Entrée</kbd> passe à la ligne dans le même bloc. <kbd>Ctrl</kbd> + <kbd>Z</kbd> annule, <kbd>Ctrl</kbd> + <kbd>Maj</kbd> + <kbd>Z</kbd> rétablit.

## Le menu « / »

Tapez `/` en début de ligne, ou après une espace, pour insérer un bloc. Continuez à taper pour filtrer la liste : par le nom du bloc dans la langue de l'interface, ou par sa commande, la même dans toutes les langues (affichée à droite de chaque entrée : `/todo`, `/table`, `/h2`…). Utilisez les flèches et <kbd>Entrée</kbd> pour choisir, ou <kbd>Échap</kbd> pour fermer le menu.

![Le menu « / » ouvert sur une ligne vide](images/slash-menu.png)

Les blocs sont regroupés par genre : texte, listes, médias, autres blocs. Chaque bloc est décrit dans [Blocs](blocks.md). Les modèles de l'espace sont aussi proposés : en choisir un insère son contenu.

## Déplacer et sélectionner des blocs

Survolez un bloc : deux boutons apparaissent à sa gauche.

- « + » (**Insérer un bloc en dessous**) ajoute un bloc vide en dessous et ouvre le menu « / ».
- « ⋮⋮ » (**Glisser pour déplacer le bloc, cliquer pour le sélectionner**) : faites-le glisser pour déplacer le bloc ailleurs dans la page, ou cliquez dessus pour sélectionner le bloc entier. Un bloc sélectionné peut être copié (<kbd>Ctrl</kbd> + <kbd>C</kbd>), coupé ou supprimé ; la barre qui apparaît au-dessus propose **Transformer en bloc synchronisé** et **Copier le lien du bloc**.

Chaque élément d'une liste a sa propre poignée : les éléments peuvent donc être réordonnés.

![Les boutons à gauche d'un bloc](images/block-handle.png)

## Mettre en forme le texte

Sélectionnez du texte : la barre de mise en forme apparaît.

![La barre de mise en forme au-dessus d'un mot sélectionné](images/formatting-toolbar.png)

| Bouton                              | Raccourci                                       |
| ----------------------------------- | ----------------------------------------------- |
| **Gras**                            | <kbd>Ctrl</kbd> + <kbd>B</kbd>                  |
| **Italique**                        | <kbd>Ctrl</kbd> + <kbd>I</kbd>                  |
| **Souligné**                        | <kbd>Ctrl</kbd> + <kbd>U</kbd>                  |
| **Barré**                           | <kbd>Ctrl</kbd> + <kbd>Maj</kbd> + <kbd>S</kbd> |
| **Exposant**                        | <kbd>Ctrl</kbd> + <kbd>.</kbd>                  |
| **Indice**                          | <kbd>Ctrl</kbd> + <kbd>,</kbd>                  |
| **Code**                            | <kbd>Ctrl</kbd> + <kbd>E</kbd>                  |
| **Lien**                            |                                                 |
| **Couleur et surlignage**           |                                                 |
| **Alignement**                      |                                                 |
| **Transformer en bloc synchronisé** |                                                 |

- **Couleur et surlignage** propose une **Couleur du texte** et une couleur de **Surlignage** : gris, marron, orange, jaune, vert, bleu, violet, rose ou rouge. **Par défaut** retire la couleur. Les couleurs s'adaptent aux thèmes clair et sombre.
- **Alignement** aligne les paragraphes et les titres : **Aligner à gauche** (<kbd>Ctrl</kbd> + <kbd>Maj</kbd> + <kbd>L</kbd>), **Centrer** (<kbd>Ctrl</kbd> + <kbd>Maj</kbd> + <kbd>E</kbd>), **Aligner à droite** (<kbd>Ctrl</kbd> + <kbd>Maj</kbd> + <kbd>R</kbd>) ou **Justifier** (<kbd>Ctrl</kbd> + <kbd>Maj</kbd> + <kbd>J</kbd>).
- **Transformer en bloc synchronisé** place les blocs touchés par la sélection dans un nouveau bloc synchronisé (voir [Blocs synchronisés](blocks.md#blocs-synchronisés)).

Sur Mac, utilisez <kbd>⌘</kbd> au lieu de <kbd>Ctrl</kbd>.

## Liens

- Sélectionnez du texte, cliquez sur **Lien**, collez ou saisissez l'adresse, puis cliquez sur **OK**.
- Coller une adresse sur du texte sélectionné en fait un lien ; une adresse tapée dans le texte devient un lien d'elle-même.
- Un clic sur un lien l'ouvre dans un nouvel onglet, sauf un lien vers un titre de la même page (`#titre`) : il fait défiler jusqu'à ce titre. Ctrl+clic ou un clic du milieu ouvre n'importe quel lien dans un nouvel onglet. Survoler un lien une seconde affiche son adresse.
- Un clic droit sur un lien affiche son adresse, avec **Modifier le lien** et **Retirer le lien**.

Pour lier une autre page de l'espace, tapez `[[` : voir [Blocs](blocks.md#liens-vers-des-pages).

![Le menu d'un lien](images/link-menu.png)

## Raccourcis Markdown

Certains blocs et formats se tapent directement, comme en Markdown :

| Tapez                                       | Pour obtenir                    |
| ------------------------------------------- | ------------------------------- |
| `#`, `##` … `######` puis une espace        | Un titre de niveau 1 à 6        |
| `-`, `*` ou `+` puis une espace             | Une liste à puces               |
| `1.` puis une espace                        | Une liste numérotée             |
| `[ ]` puis une espace                       | Une tâche                       |
| `>` puis une espace                         | Une citation                    |
| ` ``` ` (éventuellement suivi d'un langage) | Un bloc de code                 |
| `---`                                       | Un séparateur                   |
| `$$` puis une espace                        | Une formule sur sa propre ligne |
| `**texte**`                                 | Gras                            |
| `*texte*` ou `_texte_`                      | Italique                        |
| `~~texte~~`                                 | Barré                           |
| `` `texte` ``                               | Code                            |
| `==texte==`                                 | Surlignage                      |
| `$x^2$`                                     | Une formule dans le texte       |

Dans une liste, <kbd>Tab</kbd> décale un élément vers la droite et <kbd>Maj</kbd> + <kbd>Tab</kbd> le ramène.

## Coller du Markdown

Collez du texte écrit en Markdown, par exemple depuis un éditeur de texte ou un fichier `.md` : il devient les blocs et les mises en forme correspondants. Les titres, les listes à puces, numérotées et de tâches, les citations, les encadrés (`> [!note]`), les blocs de code, les séparateurs, les tableaux, le gras, l'italique, le barré, le code et les liens sont convertis.

- <kbd>Ctrl</kbd> + <kbd>Maj</kbd> + <kbd>V</kbd> (<kbd>⌘</kbd> + <kbd>Maj</kbd> + <kbd>V</kbd> sur un Mac) colle le texte tel quel.
- Annuler (<kbd>Ctrl</kbd> + <kbd>Z</kbd>) juste après le collage rend le texte tel qu'il a été collé.
- Le contenu copié avec sa mise en forme, par exemple depuis une page web ou un traitement de texte, est collé comme d'habitude. Dans un bloc de code, le texte est toujours collé tel quel.

## Coller et déposer des fichiers

Collez ou déposez des images et des fichiers dans une page : chacun devient un bloc image, vidéo, audio, PDF ou fichier, selon son genre. Voir [Blocs](blocks.md#médias-et-fichiers).

## Limitations

- Dans le Markdown collé, les formules, les surlignages, les notes de bas de page et le HTML restent du texte, et une image en ligne devient un lien vers elle.
- Sur un téléphone ou une tablette sans clavier, le Markdown collé est toujours converti.
- Un bloc ajouté par un module qui n'est pas installé sur votre serveur Trameo s'affiche comme « non pris en charge ici » : il est conservé tel quel, et peut être déplacé ou supprimé en entier.
- Un bloc écrit par une version de son module plus récente que celle installée sur votre serveur Trameo s'affiche comme tel : il est conservé tel quel, ne peut pas être modifié, et peut être déplacé ou supprimé en entier. Les blocs écrits par une version plus ancienne du module sont mis à jour à l'ouverture de la page.
- Une page qui contient du contenu que votre version de Trameo ne sait pas afficher reste en lecture seule.
