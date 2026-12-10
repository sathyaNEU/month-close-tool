/**
 * The UI's icons (Stage 14d): Tabler's outline icons, under the names the screens use. Each is decorative
 * (`aria-hidden`), as Carbon's were: the button, link or label it sits in carries the words. A screen that needs an
 * icon to speak gives it an `aria-label` and drops `aria-hidden`.
 */
import {
  IconAlertTriangleFilled,
  IconArrowsExchange,
  IconBook,
  IconCalendar,
  IconChartBar,
  IconChartLine,
  IconCircleCheckFilled,
  IconDownload,
  IconEye,
  IconEyeOff,
  IconFileCheck,
  IconFileImport,
  IconHome,
  IconListCheck,
  IconPaperclip,
  IconPlayerPlay,
  IconPlus,
  IconRefresh,
  IconSearch,
  IconSettings,
  IconShieldLock,
  IconTrash,
  IconUserCircle,
  IconX,
  type IconProps,
  type TablerIcon,
} from "@tabler/icons-react";
import type { ReactElement } from "react";

/** The stroke Closewise draws with: a little lighter than Tabler's 2, which reads heavy beside Inter. */
const STROKE = 1.75;

export type AppIcon = (props: IconProps) => ReactElement;

function decorative(Glyph: TablerIcon, name: string): AppIcon {
  const Decorative = (props: IconProps): ReactElement => <Glyph aria-hidden stroke={STROKE} {...props} />;
  Decorative.displayName = name;
  return Decorative;
}

export const Add = decorative(IconPlus, "Add");
export const Analytics = decorative(IconChartBar, "Analytics");
export const Attachment = decorative(IconPaperclip, "Attachment");
export const Book = decorative(IconBook, "Book");
export const Calendar = decorative(IconCalendar, "Calendar");
export const ChartLine = decorative(IconChartLine, "ChartLine");
export const Close = decorative(IconX, "Close");
export const CheckmarkFilled = decorative(IconCircleCheckFilled, "CheckmarkFilled");
export const DocumentImport = decorative(IconFileImport, "DocumentImport");
export const DocumentTasks = decorative(IconFileCheck, "DocumentTasks");
export const Download = decorative(IconDownload, "Download");
export const Home = decorative(IconHome, "Home");
export const ListChecked = decorative(IconListCheck, "ListChecked");
export const Matching = decorative(IconArrowsExchange, "Matching");
export const Play = decorative(IconPlayerPlay, "Play");
export const Renew = decorative(IconRefresh, "Renew");
export const Search = decorative(IconSearch, "Search");
export const Security = decorative(IconShieldLock, "Security");
export const Settings = decorative(IconSettings, "Settings");
export const TrashCan = decorative(IconTrash, "TrashCan");
export const UserAvatar = decorative(IconUserCircle, "UserAvatar");
export const View = decorative(IconEye, "View");
export const ViewOff = decorative(IconEyeOff, "ViewOff");
export const WarningFilled = decorative(IconAlertTriangleFilled, "WarningFilled");
