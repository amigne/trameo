/**
 * Page and callout icons: an emoji, an icon from Trameo's set with a color, or an uploaded
 * image (#22).
 *
 * A native icon is stored as `icon:<name>` or `icon:<name>:<color>`, an image as
 * `file:<uuid>` (64 characters at most, like the emoji). Names come from Lucide, under the ISC license; colors are
 * Trameo's named colors, plus `lightgray`. An unknown name (an icon added by a newer
 * version) shows with a neutral icon, without being lost.
 */
import {
  Activity,
  AlarmClock,
  Anchor,
  Archive,
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  AtSign,
  Award,
  Baby,
  Banknote,
  Bell,
  Bike,
  Bird,
  Book,
  Bookmark,
  BookOpen,
  Box,
  BrickWall,
  Briefcase,
  Brush,
  Bug,
  Building2,
  Bus,
  Calculator,
  Calendar,
  CalendarDays,
  Camera,
  Car,
  Cat,
  ChartColumn,
  ChartLine,
  ChartPie,
  Check,
  Circle,
  CircleAlert,
  CircleCheck,
  CircleDashed,
  CircleHelp,
  CircleMinus,
  CirclePlus,
  CircleUser,
  CircleX,
  Clipboard,
  ClipboardList,
  Clock,
  Cloud,
  Code,
  Coffee,
  Coins,
  Compass,
  CreditCard,
  Database,
  Diamond,
  Dog,
  DollarSign,
  Download,
  Droplet,
  Dumbbell,
  Euro,
  Eye,
  Feather,
  File,
  FileText,
  Fish,
  Flag,
  Flame,
  Flower2,
  Folder,
  Gamepad2,
  Gift,
  Globe,
  GraduationCap,
  Hammer,
  Hash,
  Headphones,
  Heart,
  Hexagon,
  Hourglass,
  House,
  Image,
  Inbox,
  Infinity as InfinityIcon,
  Info,
  Kanban,
  Key,
  Landmark,
  Laptop,
  Layers,
  LayoutGrid,
  Leaf,
  Library,
  Lightbulb,
  Link,
  List,
  ListChecks,
  ListTodo,
  Lock,
  type LucideIcon,
  Mail,
  Map as MapIcon,
  MapPin,
  Megaphone,
  MessageCircle,
  Mic,
  Minus,
  Monitor,
  Moon,
  Mountain,
  Music,
  Newspaper,
  Notebook,
  Package,
  Palette,
  Paperclip,
  Pencil,
  Phone,
  PiggyBank,
  Pill,
  Pizza,
  Plane,
  Plus,
  Printer,
  Puzzle,
  Quote,
  Receipt,
  RefreshCw,
  Repeat,
  Rocket,
  Scale,
  Search,
  Send,
  Server,
  Settings,
  Share2,
  Shield,
  ShoppingCart,
  Smartphone,
  Smile,
  Sparkles,
  Square,
  Star,
  Stethoscope,
  StickyNote,
  Store,
  Sun,
  Table,
  Tag,
  Target,
  Tent,
  Terminal,
  ThumbsUp,
  Timer,
  Train,
  TreePine,
  TrendingUp,
  Triangle,
  TriangleAlert,
  Trophy,
  Truck,
  Tv,
  Upload,
  User,
  Users,
  Utensils,
  Video,
  Wallet,
  Waves,
  Wrench,
  X,
  Zap,
} from "lucide-react";
import { createContext, useContext, useSyncExternalStore } from "react";
import type { FileHost } from "./files.ts";

/** Set of native icons: stored name → drawing. Never rename an entry. */
export const NATIVE_ICONS: Readonly<Record<string, LucideIcon>> = {
  activity: Activity,
  "alarm-clock": AlarmClock,
  anchor: Anchor,
  archive: Archive,
  "arrow-down": ArrowDown,
  "arrow-left": ArrowLeft,
  "arrow-right": ArrowRight,
  "arrow-up": ArrowUp,
  "at-sign": AtSign,
  award: Award,
  baby: Baby,
  banknote: Banknote,
  bell: Bell,
  bike: Bike,
  bird: Bird,
  book: Book,
  "book-open": BookOpen,
  bookmark: Bookmark,
  box: Box,
  "brick-wall": BrickWall,
  briefcase: Briefcase,
  brush: Brush,
  bug: Bug,
  building: Building2,
  bus: Bus,
  calculator: Calculator,
  calendar: Calendar,
  "calendar-days": CalendarDays,
  camera: Camera,
  car: Car,
  cat: Cat,
  "chart-bar": ChartColumn,
  "chart-line": ChartLine,
  "chart-pie": ChartPie,
  check: Check,
  circle: Circle,
  "circle-alert": CircleAlert,
  "circle-check": CircleCheck,
  "circle-dashed": CircleDashed,
  "circle-help": CircleHelp,
  "circle-minus": CircleMinus,
  "circle-plus": CirclePlus,
  "circle-user": CircleUser,
  "circle-x": CircleX,
  clipboard: Clipboard,
  "clipboard-list": ClipboardList,
  clock: Clock,
  cloud: Cloud,
  code: Code,
  coffee: Coffee,
  coins: Coins,
  compass: Compass,
  "credit-card": CreditCard,
  database: Database,
  diamond: Diamond,
  dog: Dog,
  dollar: DollarSign,
  download: Download,
  droplet: Droplet,
  dumbbell: Dumbbell,
  euro: Euro,
  eye: Eye,
  feather: Feather,
  file: File,
  "file-text": FileText,
  fish: Fish,
  flag: Flag,
  flame: Flame,
  flower: Flower2,
  folder: Folder,
  gamepad: Gamepad2,
  gift: Gift,
  globe: Globe,
  "graduation-cap": GraduationCap,
  hammer: Hammer,
  hash: Hash,
  headphones: Headphones,
  heart: Heart,
  hexagon: Hexagon,
  hourglass: Hourglass,
  house: House,
  image: Image,
  inbox: Inbox,
  infinity: InfinityIcon,
  info: Info,
  kanban: Kanban,
  key: Key,
  landmark: Landmark,
  laptop: Laptop,
  layers: Layers,
  "layout-grid": LayoutGrid,
  leaf: Leaf,
  library: Library,
  lightbulb: Lightbulb,
  link: Link,
  list: List,
  "list-checks": ListChecks,
  "list-todo": ListTodo,
  lock: Lock,
  mail: Mail,
  map: MapIcon,
  "map-pin": MapPin,
  megaphone: Megaphone,
  message: MessageCircle,
  mic: Mic,
  minus: Minus,
  monitor: Monitor,
  moon: Moon,
  mountain: Mountain,
  music: Music,
  newspaper: Newspaper,
  notebook: Notebook,
  package: Package,
  palette: Palette,
  paperclip: Paperclip,
  pencil: Pencil,
  phone: Phone,
  "piggy-bank": PiggyBank,
  pill: Pill,
  pizza: Pizza,
  plane: Plane,
  plus: Plus,
  printer: Printer,
  puzzle: Puzzle,
  quote: Quote,
  receipt: Receipt,
  refresh: RefreshCw,
  repeat: Repeat,
  rocket: Rocket,
  scale: Scale,
  search: Search,
  send: Send,
  server: Server,
  settings: Settings,
  share: Share2,
  shield: Shield,
  "shopping-cart": ShoppingCart,
  smartphone: Smartphone,
  smile: Smile,
  sparkles: Sparkles,
  square: Square,
  star: Star,
  stethoscope: Stethoscope,
  "sticky-note": StickyNote,
  store: Store,
  sun: Sun,
  table: Table,
  tag: Tag,
  target: Target,
  tent: Tent,
  terminal: Terminal,
  "thumbs-up": ThumbsUp,
  timer: Timer,
  train: Train,
  tree: TreePine,
  "trending-up": TrendingUp,
  triangle: Triangle,
  "triangle-alert": TriangleAlert,
  trophy: Trophy,
  truck: Truck,
  tv: Tv,
  upload: Upload,
  user: User,
  users: Users,
  utensils: Utensils,
  video: Video,
  wallet: Wallet,
  waves: Waves,
  wrench: Wrench,
  x: X,
  zap: Zap,
};

export const ICON_COLORS = [
  "gray",
  "lightgray",
  "brown",
  "orange",
  "yellow",
  "green",
  "blue",
  "purple",
  "pink",
  "red",
] as const;
export type IconColor = (typeof ICON_COLORS)[number];

export type ParsedIcon =
  | { kind: "emoji"; text: string }
  | { kind: "native"; name: string; color: IconColor }
  | { kind: "file"; fileId: string };

const NATIVE = /^icon:([a-z0-9-]{1,24})(?::([a-z]{1,12}))?$/;
const FILE = /^file:([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$/;

/**
 * The drawing of a native icon, a generic one for an unknown name. Only the map's own
 * entries: `constructor` or `toString` must not reach React (#464).
 */
export function nativeGlyph(name: string): LucideIcon {
  return Object.hasOwn(NATIVE_ICONS, name) ? (NATIVE_ICONS[name] ?? CircleDashed) : CircleDashed;
}

/** Reads a stored icon; null for an empty value. */
export function parseIcon(value: string | null | undefined): ParsedIcon | null {
  if (!value) return null;
  const file = FILE.exec(value);
  if (file) return { kind: "file", fileId: file[1] as string };
  if (value.startsWith("file:")) return null;
  const match = NATIVE.exec(value);
  if (!match) return value.startsWith("icon:") ? null : { kind: "emoji", text: value };
  const color = (ICON_COLORS as readonly string[]).includes(match[2] ?? "")
    ? (match[2] as IconColor)
    : "gray";
  return { kind: "native", name: match[1] as string, color };
}

/** Value to store for a native icon (the default gray is not written). */
export function nativeIcon(name: string, color: IconColor = "gray"): string {
  return color === "gray" ? `icon:${name}` : `icon:${name}:${color}`;
}

/** Value to store for an image icon (#22). */
export function fileIcon(fileId: string): string {
  return `file:${fileId}`;
}

/**
 * Files of the workspace, for image icons: given once around the interface, since icons
 * are drawn in many places (tree, lists, links, mentions). Without it, an image icon
 * shows as a neutral image glyph.
 */
const IconFiles = createContext<FileHost | null>(null);
export const IconFilesProvider = IconFiles.Provider;

/** The files given to image icons, or null. */
export function useIconFiles(): FileHost | null {
  return useContext(IconFiles);
}

const noop = () => {};
const REMOTE = { state: "remote" } as const;

function ImageIcon({
  fileId,
  size,
  className,
}: {
  fileId: string;
  size: number;
  className?: string | undefined;
}) {
  const files = useContext(IconFiles);
  // Drawn again when the local copy is replaced by the server's.
  useSyncExternalStore(
    (listener) => (files ? files.subscribe(fileId, listener) : noop),
    () => (files ? files.status(fileId) : REMOTE),
  );
  if (!files) {
    return <Image className={className} size={size} aria-hidden data-icon="image" />;
  }
  return (
    <img
      src={files.url(fileId)}
      alt=""
      aria-hidden
      draggable={false}
      width={size}
      height={size}
      data-icon-file={fileId}
      className={["trameo-icon-image", className].filter(Boolean).join(" ")}
      style={{ width: size, height: size }}
    />
  );
}

/** CSS color of a native icon (variables of the named colors). */
export function iconColor(color: IconColor): string {
  return color === "lightgray"
    ? "color-mix(in srgb, var(--trc-gray, currentColor) 55%, var(--tr-bg, transparent))"
    : `var(--trc-${color}, currentColor)`;
}

/**
 * Icon of a page, a callout or a link: the emoji as is, or the drawing of the native icon
 * at the requested size (in pixels).
 */
export function IconGlyph({
  icon,
  size = 16,
  strokeWidth = 2,
  className,
}: {
  icon: string | null | undefined;
  size?: number;
  strokeWidth?: number;
  className?: string;
}) {
  const parsed = parseIcon(icon);
  if (!parsed) return null;
  if (parsed.kind === "emoji") return <span className={className}>{parsed.text}</span>;
  if (parsed.kind === "file") {
    return <ImageIcon fileId={parsed.fileId} size={size} className={className} />;
  }
  const Glyph = nativeGlyph(parsed.name);
  return (
    <Glyph
      className={className}
      size={size}
      strokeWidth={strokeWidth}
      style={{ color: iconColor(parsed.color) }}
      data-icon={parsed.name}
      aria-hidden
    />
  );
}
