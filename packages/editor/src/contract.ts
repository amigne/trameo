/**
 * Contrat des modules de blocs.
 *
 * Les blocs de base de Trameo (`@trameo/blocks-core`) et les blocs ajoutés par des modules
 * tiers suivent exactement ce contrat : rien n'est réservé aux blocs « maison ».
 *
 * Un module apporte des blocs (nœuds ProseMirror), des marques (gras, lien…) et leurs
 * entrées dans l'interface (menu « / », barre de mise en forme). La conversion en Markdown
 * et en texte brut travaille sur le JSON ProseMirror, sans éditeur : le serveur fait la même
 * chose en Python (`trameo.blocks`), et les cas de `fixtures/blocks` vérifient que les deux
 * côtés donnent le même résultat.
 */
import type { AnyExtension, Editor, Range } from "@tiptap/core";
import type { ComponentType } from "react";

/** Un nœud au format JSON de ProseMirror, tel qu'il est stocké dans le document Yjs. */
export interface BlockNode {
  readonly type: string;
  readonly attrs?: Readonly<Record<string, unknown>>;
  readonly content?: readonly BlockNode[];
  readonly text?: string;
  readonly marks?: readonly MarkNode[];
}

export interface MarkNode {
  readonly type: string;
  readonly attrs?: Readonly<Record<string, unknown>>;
}

/** Outils de conversion fournis aux blocs. Les mêmes existent côté serveur. */
export interface MarkdownContext {
  /** Blocs enfants convertis, séparés par une ligne vide (ou par `separator`). */
  blocks(nodes: readonly BlockNode[] | undefined, separator?: string): string;
  /** Contenu en ligne d'un bloc de texte : texte échappé et marques. */
  inline(node: BlockNode): string;
  /** Texte brut d'un nœud et de ses descendants. */
  text(node: BlockNode): string;
  /** Préfixe chaque ligne : `first` pour la première, `prefix` pour les suivantes. */
  indent(text: string, prefix: string, first?: string): string;
  /** Échappe les caractères qui ont un sens en Markdown. */
  escape(text: string): string;
  /**
   * Note de bas de page : renvoie l'appel (`[^1]`) et ajoute la définition en fin de document.
   * Les notes sont numérotées dans l'ordre où la conversion les rencontre.
   */
  footnote(text: string): string;
  /** Titre actuel d'une page de l'espace, s'il est connu (null sinon). */
  pageTitle(id: string): string | null;
  /** Other names of a page (#4), or null when not known. */
  pageAliases(id: string): readonly string[] | null;
  /** Document entier en cours de conversion (null hors d'une conversion de document). */
  readonly root: BlockNode | null;
}

/** Ce que la conversion d'une page peut savoir de son espace. */
export interface MarkdownOptions {
  /** Titre actuel d'une page ; sans lui, les liens gardent le titre enregistré. */
  pageTitle?(id: string): string | null | undefined;
  /** Other names of a page (#4); without it, a link chosen by an alias keeps showing it. */
  pageAliases?(id: string): readonly string[] | null | undefined;
}

export type IconComponent = ComponentType<{ size?: number; strokeWidth?: number }>;

/** Entrée du menu « / ». */
export interface SlashItem {
  readonly id: string;
  /**
   * Stable English command typed after "/" (`tabs`, `h1`, `todo`), the same whatever the
   * interface language. Lowercase letters, digits and hyphens; unique across modules.
   */
  readonly command: string;
  readonly title: string;
  readonly description?: string;
  /** Mots-clés de recherche, en plus du titre (sans tenir compte des accents). */
  readonly keywords?: readonly string[];
  readonly icon?: IconComponent;
  /** Rubrique du menu : « Texte », « Listes », « Médias »… */
  readonly group?: string;
  /** Faux : l'entrée n'est pas proposée (envoi de fichiers impossible, par exemple). */
  isAvailable?(editor: Editor): boolean;
  /** Remplace `range` (le « /recherche » tapé) par le bloc. */
  run(editor: Editor, range: Range): void;
}

/** Bouton de la barre de mise en forme qui s'affiche sur une sélection. */
export interface ToolbarItem {
  readonly id: string;
  readonly title: string;
  readonly icon: IconComponent;
  /** Raccourci affiché dans l'infobulle, par exemple « Mod+B ». */
  readonly shortcut?: string;
  isActive(editor: Editor): boolean;
  /** Action du bouton. Ignorée si `panel` est fourni. */
  run(editor: Editor): void;
  /** Panneau ouvert par le bouton, à la place de la rangée (choix d'une couleur…). */
  readonly panel?: ComponentType<ToolbarPanelProps>;
}

export interface ToolbarPanelProps {
  editor: Editor;
  /** Referme le panneau et revient à la rangée de boutons. */
  close(): void;
}

/** Barre d'outils affichée tant que le curseur est dans un bloc de ce type (tableau…). */
export interface ContextToolbar {
  /** Nom accessible de la barre, par exemple « Tableau ». */
  readonly label: string;
  readonly items: readonly ToolbarItem[];
}

export interface BlockDefinition {
  /** Nom du nœud ProseMirror, stocké dans les documents. Préfixez-le pour un module tiers. */
  readonly type: string;
  /** Version du format du bloc, pour de futures migrations. */
  readonly version: number;
  /** Nœud TipTap et extensions associées (raccourcis, règles de saisie…). */
  readonly extensions: readonly AnyExtension[];
  readonly slash?: readonly SlashItem[];
  /** Conversion en Markdown. Sans elle, le contenu des enfants est repris tel quel. */
  toMarkdown?(node: BlockNode, ctx: MarkdownContext): string;
  /** Texte brut pour la recherche. Sans elle, le texte des descendants. */
  plainText?(node: BlockNode, ctx: MarkdownContext): string;
  /** Barre d'outils quand le curseur est dans ce bloc. */
  readonly contextToolbar?: ContextToolbar;
}

export interface MarkDefinition {
  readonly type: string;
  readonly extensions: readonly AnyExtension[];
  /** Délimiteurs Markdown. Sans eux, le texte est repris sans la marque. */
  readonly markdown?: {
    open(attrs: Readonly<Record<string, unknown>>): string;
    close(attrs: Readonly<Record<string, unknown>>): string;
    /** Le texte à l'intérieur n'est pas échappé (code). */
    readonly raw?: boolean;
  };
  readonly toolbar?: ToolbarItem;
}

export interface TrameoModule {
  /** Identifiant stable, par exemple « core » ou « progress ». */
  readonly id: string;
  readonly name: string;
  readonly blocks?: readonly BlockDefinition[];
  readonly marks?: readonly MarkDefinition[];
  /** Extensions sans nœud ni marque (raccourcis, comportements, attributs communs). */
  readonly extensions?: readonly AnyExtension[];
  /** Boutons de la barre de mise en forme qui ne sont pas liés à une marque (alignement…). */
  readonly toolbar?: readonly ToolbarItem[];
}

/** Aide au typage pour écrire un module. */
export function defineModule(module: TrameoModule): TrameoModule {
  return module;
}
