# API

Les scripts et autres applications utilisent Trameo par son API : ils listent les pages d'un espace, lisent et écrivent des pages en Markdown, définissent des propriétés, ajoutent des lignes de bases de données, envoient des fichiers et cherchent.

## Pour commencer

1. Créez un [jeton d'API](getting-started.md#jetons-dapi) : **Lecture et écriture** pour modifier des pages, **Lecture seule** sinon.
2. Envoyez-le avec chaque requête, dans l'en-tête `Authorization: Bearer <jeton>`.

Le jeton agit avec vos droits, dans les espaces qu'il atteint. Ses modifications apparaissent dans l'[historique de la page](history.md) comme les vôtres, et peuvent y être annulées.

La référence de l'API, un document OpenAPI, est publiée avec chaque version de Trameo (`trameo-openapi.json`). Elle s'ouvre dans n'importe quel visualiseur OpenAPI.

![Les jetons d'API d'un compte](images/account-tokens.png)

## Exemples

Avec `TRAMEO` l'adresse du serveur et `TOKEN` le jeton :

Lister vos espaces, puis les pages de l'un d'eux :

```bash
curl -H "Authorization: Bearer $TOKEN" "$TRAMEO/api/v1/workspaces"
curl -H "Authorization: Bearer $TOKEN" "$TRAMEO/api/v1/workspaces/<espace>/pages"
```

Lire une page en Markdown :

```bash
curl -H "Authorization: Bearer $TOKEN" "$TRAMEO/api/v1/pages/<page>/markdown"
```

Créer une page à partir de Markdown, dans un dossier, avec une valeur de propriété :

```bash
curl -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  "$TRAMEO/api/v1/workspaces/<espace>/pages" \
  -d '{"title": "Notes de version", "parent_id": "<dossier>", "markdown": "## Changements\n\n- [ ] Tag", "properties": {"Statut": "Brouillon"}}'
```

Ajouter du texte à la fin d'une page (`"mode": "replace"` remplace son contenu) :

```bash
curl -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  "$TRAMEO/api/v1/pages/<page>/content" -d '{"markdown": "Fait **aujourd'"'"'hui**."}'
```

Changer une propriété :

```bash
curl -X PATCH -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  "$TRAMEO/api/v1/pages/<page>/properties" -d '{"values": {"Statut": "Terminé"}}'
```

## Ce que couvre l'API

- Les espaces, et l'arborescence d'un espace : pages, dossiers, bases de données, avec leurs tags ; les [modèles](templates.md) d'un espace, et ses [consignes pour l'IA](ai-assistant.md#consignes-pour-lia).
- Les pages lues en Markdown ; les pages créées à partir de Markdown, éventuellement d'un modèle ; du Markdown ajouté à la fin d'une page ou à la place de son contenu, ou dans la section sous l'un de ses titres. Les liens `[[Titre]]` mènent aux pages de l'espace portant ce titre, et `[libellé](/p/<id>)` à la page portant cet identifiant.
- Le déplacement d'une page sous un dossier ou une page, ou à la racine ; l'ajout et le retrait de ses tags par leur nom.
- Les valeurs de propriétés des pages et des lignes de bases de données, par nom ou identifiant de propriété.
- Les [bases de données](databases.md) : en lire une, ajouter, modifier et retirer des lignes, exporter en CSV.
- Les tags, les fichiers (envoi et lecture) et la [recherche](search.md), par mots ou par sens.

## Conventions

- Erreurs : un corps JSON avec `detail` (un message), `code` (stable, pour les scripts) et `params`. 401 : jeton absent ou invalide ; 403 : non autorisé (rôle, jeton en lecture seule) ; 404 : inconnu, ou invisible pour vous ; 422 : données invalides ; 429 : trop de requêtes, réessayez après le délai de l'en-tête `Retry-After`.
- Les listes renvoient tous leurs éléments ; les recherches renvoient au plus `limit` résultats.
- Versions : dans `/api/v1`, les opérations de la référence gardent leurs chemins, paramètres et champs ; de nouveaux paramètres facultatifs et de nouveaux champs peuvent apparaître. Une opération qui doit changer est d'abord marquée obsolète dans la référence, et conservée au moins deux versions.

## Outils d'IA (MCP)

Les outils d'IA compatibles avec le Model Context Protocol (assistants de bureau, agents de programmation…) peuvent chercher, lire et écrire dans vos espaces. Donnez-leur l'adresse `https://<votre serveur>/api/mcp` et un [jeton d'API](getting-started.md#jetons-dapi) :

- avec un jeton **Lecture seule**, l'outil liste les espaces et leurs pages, cherche (par mots ou par sens), lit les pages et les bases de données ;
- avec un jeton **Lecture et écriture**, il peut aussi créer des pages, écrire dans une page ou dans une section sous un titre, définir des propriétés, déplacer des pages, définir leurs tags et ajouter des lignes de bases de données.

L'outil lit aussi les [consignes pour l'IA](ai-assistant.md#consignes-pour-lia) de vos espaces, et la liste de leurs modèles, pour ranger et mettre en forme les pages comme ils l'attendent.

Quand il écrit, l'outil peut lier une autre page de l'espace : `[[Titre]]` pour une page portant ce titre, ou `[libellé](/p/<id>)` pour une page par son identifiant. Un lien qu'il ne peut pas établir — une page inconnue, ou qu'il n'a pas le droit de lire — est conservé tel quel et signalé parmi les avertissements du résultat.

Un outil peut aussi proposer vos pages, vos bases de données et vos [consignes pour l'IA](ai-assistant.md#consignes-pour-lia) comme ressources à joindre à une conversation, ainsi que deux prompts prêts à l'emploi :

- « Summarise what Trameo knows about… » (résumer ce que Trameo sait d'un sujet) : cherche un sujet dans vos espaces et résume ce qu'en disent leurs pages, sans rien modifier ;
- « Document this project in Trameo » (documenter un projet dans Trameo, jeton Lecture et écriture) : écrit ce que l'on sait d'un projet dans Trameo, en suivant les consignes et les modèles de l'espace.

Par exemple, avec Claude Code :

```bash
claude mcp add --transport http trameo https://notes.example.org/api/mcp --header "Authorization: Bearer $TOKEN"
```

Les autres outils prennent la même adresse et le même en-tête dans leurs réglages, souvent sous cette forme :

```json
{
  "mcpServers": {
    "trameo": {
      "type": "http",
      "url": "https://notes.example.org/api/mcp",
      "headers": { "Authorization": "Bearer trm_…" }
    }
  }
}
```

L'outil agit avec vos droits, dans les espaces que le jeton atteint ; ses modifications apparaissent dans l'historique des pages comme les vôtres.

L'outil est un modèle d'IA : il ne lit que les pages que **Tous les modèles** peuvent lire, et rien d'un espace où l'IA est désactivée (voir [Tenir des dossiers et des pages à l'écart de l'IA](ai-assistant.md#tenir-des-dossiers-et-des-pages-à-lécart-de-lia)).

### Ajouter Trameo comme connecteur

Les assistants qui ajoutent un connecteur par son adresse (Claude, ChatGPT…) n'ont pas besoin de jeton : une fois que l'administrateur a autorisé les [applications connectées](administration.md#applications-connectées), ajoutez un connecteur personnalisé avec l'adresse `https://<votre serveur>/api/mcp`. L'assistant ouvre Trameo : connectez-vous si besoin, choisissez l'accès et les espaces, puis cliquez sur **Autoriser**. L'accès donné à un connecteur ne fonctionne que par cette adresse, pas avec le reste de l'API.

![La page de consentement d'un connecteur](images/oauth-consent.png)

La connexion figure dans **Mon compte** › **Jetons d'API** comme **Application connectée** : l'assistant la renouvelle de lui-même, jusqu'à ce que vous la révoquiez ou la laissiez inutilisée 30 jours.

## Limites

- Un jeton ne peut pas gérer les jetons, le mot de passe, les appareils ni l'instance.
- La création de dossiers, les commentaires, les automatisations et les membres d'un espace ne font pas partie de l'API.
- Les requêtes faites avec un même jeton sont limitées en nombre par minute.
- Les outils d'IA reçoivent de Trameo des outils seulement, ni ressources ni prompts.
