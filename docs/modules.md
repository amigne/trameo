# Écrire un module de blocs

Un module ajoute des blocs à l'éditeur de Trameo. Les blocs de base (`packages/blocks-core`) sont eux-mêmes un module : tout ce qu'ils font, un module tiers peut le faire. L'exemple complet se trouve dans [`extensions/progress`](../extensions/progress), un bloc « barre de progression ». Les choix de conception sont expliqués dans l'[ADR 0005](adr/0005-modules-de-blocs.md).

Un module comporte deux parties :

| Partie  | Paquet                                 | Rôle                                                                  |
| ------- | -------------------------------------- | --------------------------------------------------------------------- |
| Web     | npm, exporte un `TrameoModule`         | Le bloc dans l'éditeur : nœud TipTap, vue React, menu « / », Markdown |
| Serveur | Python, point d'entrée `trameo.blocks` | Export Markdown et texte pour la recherche, sans navigateur           |

La partie serveur est facultative. Sans elle, l'export d'une page reprend le texte du bloc, ou ses attributs dans un commentaire HTML.

Un module importe uniquement l'API des modules, `@trameo/module-api` côté web et `trameo_module_api` côté serveur, et déclare la plage de versions qu'il prend en charge (`api: "^1.0"`) ainsi qu'un manifeste `trameo-module.json`. Voir [l'API des modules](module-api.md) (en anglais) et l'[ADR 0048](adr/0048-module-api.md).

## 1. Le bloc dans l'éditeur

```tsx
import { defineModule, Node } from "@trameo/module-api";

const Sensor = Node.create({
  name: "haSensor", // préfixé par le nom du module, et stocké dans les documents
  group: "block",
  atom: true,
  addAttributes: () => ({ entity: { default: "" } }),
  parseHTML: () => [{ tag: "div[data-ha-sensor]" }],
  renderHTML: ({ HTMLAttributes }) => ["div", { "data-ha-sensor": "", ...HTMLAttributes }],
  // addNodeView: () => ReactNodeViewRenderer(SensorView),
});

export default defineModule({
  id: "ha",
  name: "Home Assistant",
  api: "^1.0",
  blocks: [
    {
      type: "haSensor",
      version: 1,
      extensions: [Sensor],
      slash: [
        {
          id: "ha-sensor",
          command: "ha-sensor",
          title: "Capteur",
          keywords: ["domotique", "sensor"],
          group: "Modules",
          run: (editor, range) =>
            editor.chain().focus().deleteRange(range).insertContent({ type: "haSensor" }).run(),
        },
      ],
      toMarkdown: (node, ctx) => `Capteur ${ctx.escape(String(node.attrs?.entity ?? ""))}`,
      plainText: (node) => String(node.attrs?.entity ?? ""),
    },
  ],
});
```

Points à respecter :

- **Le type est définitif.** Il est enregistré dans chaque page qui contient le bloc. Préfixez-le par l'identifiant du module, en camelCase, sans tiret.
- **Les attributs aussi.** Pour faire évoluer un bloc, ajoutez des attributs avec une valeur par défaut, et incrémentez `version`. Pour renommer ou transformer un attribut, déclarez une migration (`migrations`, des deux côtés) : voir [Block migrations](module-api.md#block-migrations) et l'[ADR 0049](adr/0049-block-migrations.md).
- **La conversion travaille sur le JSON ProseMirror** (`BlockNode`), pas sur l'éditeur : elle doit rester pure. `ctx` fournit `blocks`, `inline`, `text`, `indent` et `escape`, avec les mêmes règles que le serveur.
- Deux modules ne peuvent pas déclarer le même type : le registre refuse de démarrer et nomme les deux modules.
- **Chaque entrée du menu « / » a une commande en anglais** (`command`), la même quelle que soit la langue de l'interface : minuscules, chiffres et tirets, unique parmi tous les modules (le registre refuse sinon). Elle passe avant le titre dans la recherche et s'affiche à droite de l'entrée. Préfixez-la par l'identifiant du module.
- **Interface d'un bloc.** Outre le menu « / », un bloc peut déclarer une barre d'outils affichée tant que le curseur est dedans (`contextToolbar`, comme celle du tableau), et un bouton de la barre de mise en forme peut ouvrir un panneau (`panel`, comme le choix des couleurs). Un module peut aussi ajouter des boutons à cette barre sans marque (`toolbar`, comme l'alignement).
- **Ce qui ne se partage pas ne s'écrit pas.** Un état d'affichage (bloc replié, onglet choisi) reste dans la vue : l'écrire dans la page le changerait pour tout le monde, et un lecteur ne le pourrait pas.
- **Couleurs par nom** (`red`, `blue`…, voir `COLORS` dans `@trameo/blocks-core`), pas par valeur : le thème choisit la teinte.
- **Notes et liens dans l'export.** `ctx.footnote(texte)` renvoie l'appel de note (`[^1]`) et ajoute sa définition en fin de page ; `ctx.pageTitle(id)` donne le titre actuel d'une page de l'espace, ou null. Côté serveur : `ctx.footnote` et `ctx.page_title`. `ctx.root` donne le document entier en cours de conversion, comme le fait le sommaire (même nom des deux côtés).
- **Un lien vers une page** passe par `pageHostOf(editor)` (recherche, ouverture) et `usePage(editor, id)` (titre actuel), sans connaître l'arbre ni le routage.
- **Un bloc qui joint un fichier** l'enregistre dans un attribut nommé `fileId` ([ADR 0008](adr/0008-fichiers-joints.md)). Le serveur relève cet attribut pour les droits de lecture, le ménage et l'export zip, sans rien savoir du bloc. Dans la vue, `fileHostOf(editor)` donne l'hôte des fichiers (`add` pour envoyer un `File`, `canUpload`), et `useFile(editor, fileId)` l'adresse à afficher et l'état d'envoi. Dans l'export, `exportPath(fileId, nom)` donne le chemin du fichier dans le zip ; `export_path` de `trameo_module_api` fait de même côté serveur.

## 2. La conversion côté serveur

```python
from trameo_module_api import BlockConverter, BlockModule, MarkdownContext, Node


def to_markdown(node: Node, ctx: MarkdownContext) -> str:
    return f"Capteur {ctx.escape(str((node.get('attrs') or {}).get('entity', '')))}"


module = BlockModule(
    id="ha",
    name="Home Assistant",
    blocks=(BlockConverter("haSensor", to_markdown),),
)
```

```toml
# pyproject.toml du paquet
[project.entry-points."trameo.blocks"]
ha = "trameo_block_ha:module"
```

Les nombres lus dans Yjs sont normalisés comme en JavaScript (`1.0` devient `1`), de sorte que les deux conversions donnent le même texte.

## 3. Des cas partagés

Ajoutez un fichier dans `fixtures/blocks/` avec `"modules": ["ha"]`, un document, le Markdown et le texte attendus. Les tests du client (`apps/web/src/modules.test.ts`) et du serveur (`server/tests/test_blocks.py`) le vérifient tous les deux, une fois le module installé.

## 4. Installer le module

Le module est installé à la compilation, puis on reconstruit les images.

**Web.** Ajoutez le paquet aux dépendances de `apps/web`, puis à la liste de `apps/web/src/modules.ts` :

```ts
import haModule from "trameo-block-ha";

export const modules = [coreModule, progressModule, haModule];
```

Si le module a une feuille de style, importez-la dans `apps/web/src/styles.css`. Un module placé dans `extensions/` fait partie de l'espace de travail pnpm : copiez aussi son `package.json` dans `deploy/web.Dockerfile`.

**Serveur.** Ajoutez le paquet au groupe `modules` de `server/pyproject.toml`. Pour un dossier de `extensions/`, ajoutez aussi une source `path` dans `[tool.uv.sources]`. Lancez ensuite `uv lock`. Le point d'entrée suffit à le faire découvrir au démarrage ; le journal affiche `module de blocs chargé`.

```bash
docker compose up -d --build
```

## Ce qui se passe sans le module

Un appareil qui n'a pas le module affiche le bloc comme « non pris en charge ici » et le conserve intact : il n'est ni modifié ni effacé, même si l'on édite le reste de la page (voir `packages/editor/src/preserve.ts`). On peut le déplacer ou le supprimer comme un bloc entier.

Un module s'exécute avec les mêmes droits que Trameo : n'installez que des modules dont vous lisez ou approuvez le code.
