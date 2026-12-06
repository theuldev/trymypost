import { type ComponentType, type SVGProps } from "react";
import { HugeiconsIcon, type IconSvgElement } from "@hugeicons/react";
import {
  AlertTriangle as AlertTriangleData,
  ArrowLeft as ArrowLeftData,
  Bold as BoldData,
  BookOpen as BookOpenData,
  Briefcase as BriefcaseData,
  Building2 as Building2Data,
  Calendar as CalendarData,
  CalendarDays as CalendarDaysData,
  Check as CheckData,
  CheckCircle as CheckCircleData,
  CheckmarkCircle02Icon as CheckCircle2Data,
  ChevronDown as ChevronDownData,
  ChevronLeft as ChevronLeftData,
  ChevronRight as ChevronRightData,
  ClipboardList as ClipboardListData,
  Clock as ClockData,
  CodeIcon as Code2Data,
  Coins as CoinsData,
  Columns2 as Columns2Data,
  Copy as CopyData,
  Cpu as CpuData,
  Database as DatabaseData,
  DollarSign as DollarSignData,
  Download as DownloadData,
  PencilEditIcon as Edit3Data,
  Eye as EyeData,
  FilePlus as FilePlusData,
  FileSearch as FileSearchData,
  FileText as FileTextData,
  Flag as FlagData,
  FolderOpen as FolderOpenData,
  Globe as GlobeData,
  Heart as HeartData,
  HelpCircleIcon as HelpCircleData,
  History as HistoryData,
  Image as ImageData,
  Inbox as InboxData,
  Info as InfoData,
  Italic as ItalicData,
  SquareKanbanIcon as KanbanSquareData,
  Key as KeyData,
  LayoutDashboard as LayoutDashboardData,
  Lightbulb as LightbulbData,
  Link2 as Link2Data,
  List as ListData,
  ListChecks as ListChecksData,
  Loading03Icon as Loader2Data,
  LoaderCircle as LoaderCircleData,
  Logout01Icon as LogOutData,
  Mail as MailData,
  MapPin as MapPinData,
  Menu as MenuData,
  Minus as MinusData,
  Moon as MoonData,
  Palette as PaletteData,
  PanelLeftClose as PanelLeftCloseData,
  PanelLeftOpen as PanelLeftOpenData,
  PenLine as PenLineData,
  Pencil as PencilData,
  Plus as PlusData,
  RefreshCw as RefreshCwData,
  RotateCcw as RotateCcwData,
  RotateCw as RotateCwData,
  Save as SaveData,
  Search as SearchData,
  Settings as SettingsData,
  Share2 as Share2Data,
  Shield as ShieldData,
  ShieldCheck as ShieldCheckData,
  SlidersHorizontalIcon as SlidersData,
  Sparkles as SparklesData,
  SquarePen as SquarePenData,
  Sun as SunData,
  Tag as TagData,
  Target as TargetData,
  Trash2 as Trash2Data,
  TrendingUp as TrendingUpData,
  Underline as UnderlineData,
  UnplugIcon as UnplugData,
  Upload as UploadData,
  CloudUploadIcon as UploadCloudData,
  MagicWand01Icon as Wand2Data,
  X as XData,
  XCircle as XCircleData,
  Zap as ZapData
} from "@hugeicons/core-free-icons";

export type IconComponent = ComponentType<SVGProps<SVGSVGElement> & { size?: number | string; strokeWidth?: number }>;
type HugeIconProps = SVGProps<SVGSVGElement> & { size?: number | string; strokeWidth?: number };

function createHugeIcon(icon: IconSvgElement): IconComponent {
  return function HugeIcon({ className, size = 24, strokeWidth = 1.5, ...props }: HugeIconProps) {
    return (
      <HugeiconsIcon
        icon={icon}
        size={size}
        strokeWidth={strokeWidth}
        color="currentColor"
        className={className ? `hugeicons-icon ${className}` : "hugeicons-icon"}
        {...props}
      />
    );
  };
}

export const AlertTriangle = createHugeIcon(AlertTriangleData)
export const ArrowLeft = createHugeIcon(ArrowLeftData)
export const Bold = createHugeIcon(BoldData)
export const BookOpen = createHugeIcon(BookOpenData)
export const Briefcase = createHugeIcon(BriefcaseData)
export const Building2 = createHugeIcon(Building2Data)
export const Calendar = createHugeIcon(CalendarData)
export const CalendarDays = createHugeIcon(CalendarDaysData)
export const Check = createHugeIcon(CheckData)
export const CheckCircle = createHugeIcon(CheckCircleData)
export const CheckCircle2 = createHugeIcon(CheckCircle2Data)
export const ChevronDown = createHugeIcon(ChevronDownData)
export const ChevronLeft = createHugeIcon(ChevronLeftData)
export const ChevronRight = createHugeIcon(ChevronRightData)
export const ClipboardList = createHugeIcon(ClipboardListData)
export const Clock = createHugeIcon(ClockData)
export const Code2 = createHugeIcon(Code2Data)
export const Coins = createHugeIcon(CoinsData)
export const Columns2 = createHugeIcon(Columns2Data)
export const Copy = createHugeIcon(CopyData)
export const Cpu = createHugeIcon(CpuData)
export const Database = createHugeIcon(DatabaseData)
export const DollarSign = createHugeIcon(DollarSignData)
export const Download = createHugeIcon(DownloadData)
export const Edit3 = createHugeIcon(Edit3Data)
export const Eye = createHugeIcon(EyeData)
export const FilePlus = createHugeIcon(FilePlusData)
export const FileSearch = createHugeIcon(FileSearchData)
export const FileText = createHugeIcon(FileTextData)
export const Flag = createHugeIcon(FlagData)
export const FolderOpen = createHugeIcon(FolderOpenData)
export const Globe = createHugeIcon(GlobeData)
export const Heart = createHugeIcon(HeartData)
export const HelpCircle = createHugeIcon(HelpCircleData)
export const History = createHugeIcon(HistoryData)
export const Image = createHugeIcon(ImageData)
export const Inbox = createHugeIcon(InboxData)
export const Info = createHugeIcon(InfoData)
export const Italic = createHugeIcon(ItalicData)
export const KanbanSquare = createHugeIcon(KanbanSquareData)
export const Key = createHugeIcon(KeyData)
export const LayoutDashboard = createHugeIcon(LayoutDashboardData)
export const Lightbulb = createHugeIcon(LightbulbData)
export const LogOut = createHugeIcon(LogOutData)
export const Link2 = createHugeIcon(Link2Data)
export const List = createHugeIcon(ListData)
export const ListChecks = createHugeIcon(ListChecksData)
export const Loader2 = createHugeIcon(Loader2Data)
export const LoaderCircle = createHugeIcon(LoaderCircleData)
export const Mail = createHugeIcon(MailData)
export const MapPin = createHugeIcon(MapPinData)
export const Menu = createHugeIcon(MenuData)
export const Minus = createHugeIcon(MinusData)
export const Moon = createHugeIcon(MoonData)
export const Palette = createHugeIcon(PaletteData)
export const PanelLeftClose = createHugeIcon(PanelLeftCloseData)
export const PanelLeftOpen = createHugeIcon(PanelLeftOpenData)
export const PenLine = createHugeIcon(PenLineData)
export const Pencil = createHugeIcon(PencilData)
export const Plus = createHugeIcon(PlusData)
export const RefreshCw = createHugeIcon(RefreshCwData)
export const RotateCcw = createHugeIcon(RotateCcwData)
export const RotateCw = createHugeIcon(RotateCwData)
export const Save = createHugeIcon(SaveData)
export const Search = createHugeIcon(SearchData)
export const Settings = createHugeIcon(SettingsData)
export const Share2 = createHugeIcon(Share2Data)
export const Shield = createHugeIcon(ShieldData)
export const ShieldCheck = createHugeIcon(ShieldCheckData)
export const Sliders = createHugeIcon(SlidersData)
export const Sparkles = createHugeIcon(SparklesData)
export const SquarePen = createHugeIcon(SquarePenData)
export const Sun = createHugeIcon(SunData)
export const Tag = createHugeIcon(TagData)
export const Target = createHugeIcon(TargetData)
export const Trash2 = createHugeIcon(Trash2Data)
export const TrendingUp = createHugeIcon(TrendingUpData)
export const Underline = createHugeIcon(UnderlineData)
export const Unplug = createHugeIcon(UnplugData)
export const Upload = createHugeIcon(UploadData)
export const UploadCloud = createHugeIcon(UploadCloudData)
export const Wand2 = createHugeIcon(Wand2Data)
export const X = createHugeIcon(XData)
export const XCircle = createHugeIcon(XCircleData)
export const Zap = createHugeIcon(ZapData)
