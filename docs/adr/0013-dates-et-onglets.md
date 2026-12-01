# ADR 0013 — Dates dans le texte et onglets

- **Statut** : accepté
- **Date** : 2026-12-01

## Contexte

L'import de Notion aplatissait deux éléments courants (ADR 0011) :

- les **mentions de date** (`@3 septembre 2026`, plages, rappels), devenues du texte figé ;
- les **onglets**, devenus des blocs repliables : le contenu restait, la présentation était perdue.

Ces deux éléments sont aussi utiles sans import ([amigne/trameo#6](https://github.com/amigne/trameo/issues/6), [amigne/trameo#7](https://github.com/amigne/trameo/issues/7)). Pour les dates, chaque personne doit les voir **dans le format qu'elle a choisi** : deux lecteurs de la même page voient la même date, chacun à sa façon.

## Décision

### Dates

- **Nœud `date`** dans le texte, avec deux attributs :
  - `start` : la date ;
  - `end` : la fin d'une plage, facultative.
- **Deux formes de valeur** :

  | Forme         | Exemple             | Sens                                                              |
  | ------------- | ------------------- | ----------------------------------------------------------------- |
  | jour          | `2026-09-03`        | un jour du calendrier, le même partout, sans fuseau               |
  | jour et heure | `2026-09-03T12:30Z` | un instant en UTC, à la minute, affiché dans le fuseau du lecteur |

  Une fin a la même forme que le début. Une valeur illisible reste dans la page ; elle s'affiche barrée (« Date invalide »).

- **Saisie** :
  - « @ » propose des dates avec les membres : « Aujourd'hui », « Demain », « Hier », « Maintenant », ou la date tapée (`3/9`, `3/9/2026`, `2026-09-03`, `3 sept`, `1er décembre 2026`). Sans année, c'est la prochaine occurrence ;
  - « /date » insère la date du jour et ouvre le panneau de modification.
- **Panneau** (clic sur une date) : champs de date natifs du navigateur, cases « Heure » et « Date de fin », boutons « Aujourd'hui » et « Supprimer ». Les champs natifs sont accessibles et suivent la langue du système, sans bibliothèque de calendrier.
- **Préférences du lecteur**, enregistrées dans le compte (`users.preferences`, JSON, migration 0008), pour qu'elles suivent la personne sur tous ses appareils :
  - `date_format` : « 3 sept. 2026 » (`medium`, par défaut), « 03/09/2026 » (`numeric`), « 2026-09-03 » (`iso`), « jeudi 3 septembre 2026 » (`long`) ;
  - `relative_dates` : « aujourd'hui », « demain », « dans 3 jours » pour les dates à moins d'une semaine.

  Elles se règlent dans **Mon compte › Affichage**, et s'appliquent aussitôt aux pages ouvertes. L'éditeur les reçoit par un `DateHost`, comme le `PeopleHost` des mentions (ADR 0011). Les échéances des tâches suivent le même format.

- **Markdown et texte brut** : la valeur neutre, `2026-09-03`, `2026-09-03 12:30 UTC`, `2026-12-21 → 2027-01-04`. Le fichier ne dépend ainsi pas de la personne qui exporte, et il se relit sans ambiguïté. La recherche indexera ce même texte.
- **Import Notion** : `mention.date` devient une date. Une heure avec décalage (`+02:00`) ou avec un fuseau à part (`time_zone`) est convertie en UTC. Un rappel est une date comme une autre : le rappel lui-même n'est pas repris. « @Aujourd'hui » dans un modèle devient la date de l'import.

### Onglets

| Bloc    | Nœud   | Contenu             | Attributs                                       |
| ------- | ------ | ------------------- | ----------------------------------------------- |
| Onglets | `tabs` | `tab+`              | —                                               |
| Volet   | `tab`  | `block+` (isolante) | `title` (sinon « Onglet n »), `icon` facultatif |

- **L'onglet ouvert n'est pas enregistré** (même principe que le bloc repliable, ADR 0009) : chacun voit la page à sa façon, et un lecteur peut changer d'onglet. Le premier s'ouvre par défaut. Quand le curseur entre dans un volet caché (au clavier, par exemple), ce volet s'ouvre.
- **Accessibilité** : motif ARIA `tablist` / `tab` / `tabpanel`. Flèches, Début et Fin pour changer d'onglet, Entrée pour écrire dans le volet, F2 ou double-clic pour renommer.
- **Barre « Onglets »** (`contextToolbar`) : ajouter un onglet après celui du curseur, le déplacer à gauche ou à droite, retirer les onglets (chaque volet devient un titre de niveau 3 suivi de son contenu), supprimer l'onglet. Le bouton « + » de la barre d'onglets ajoute un volet à la fin. Au plus 20 volets.
- **Volets cachés** par un attribut propre (`data-inactive`), masqué à l'écran seulement : la version imprimable affiche tous les volets, chacun avec son titre.
- **Markdown** : un `<details>` par volet, le premier ouvert. Le titre et le contenu restent groupés, et l'import de Trameo les relit comme des blocs repliables.
- **Texte brut** : le titre de chaque volet, puis son contenu.
- **Import Notion** : le bloc `tab` devient des onglets. Chaque enfant est un paragraphe : son texte est le titre du volet, son icône celle du volet, ses enfants le contenu. Au-delà de 20 volets, les suivants rejoignent le dernier, chacun sous un titre.

## Conséquences

- Un appareil resté sur une version antérieure affiche ces nouveaux nœuds comme « non pris en charge ici », sans les perdre (ADR 0005).
- `PATCH /me` accepte `name` et `preferences`, chacun facultatif. `UserOut` donne les préférences ; un compte gardé en cache par une version antérieure prend les valeurs par défaut.
- Le format des dates est en français (`fr-FR`), comme le reste de l'interface. Les formats viendront avec la traduction de l'interface.

## Options écartées

- **Format de date choisi par l'auteur, enregistré dans le nœud** : la page s'imposerait à tous ses lecteurs.
- **Format libre** (`%d/%m`) : quatre formats couvrent l'usage courant, sans risque d'un format illisible.
- **Instant avec le fuseau de l'auteur** (`+02:00`) : deux valeurs différentes pour le même instant. L'UTC ne laisse qu'une valeur, et l'affichage suit le lecteur.
- **Préférences dans le navigateur** : elles ne suivraient pas la personne d'un appareil à l'autre.
- **Bibliothèque de calendrier** : les champs natifs suffisent, sans poids supplémentaire.
- **Onglet ouvert enregistré dans la page** : il changerait pour tout le monde à chaque clic, et un lecteur ne pourrait pas changer d'onglet.
- **Onglets en titres dans l'export Markdown** : le niveau de titre dépend du contexte, et les volets se confondraient avec le reste de la page.
