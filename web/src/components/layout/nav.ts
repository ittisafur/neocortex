import type { LucideIcon } from "lucide-react";
import {
  BookOpen,
  Brain,
  Building2,
  CalendarCheck,
  FileSearch,
  FileText,
  Filter,
  LayoutDashboard,
  LineChart,
  ListOrdered,
  Phone,
  PhoneCall,
  Settings,
  Target,
  Users,
} from "lucide-react";

export type NavItem = {
  title: string;
  href: string;
  icon: LucideIcon;
};

export type NavGroup = {
  title: string;
  items: NavItem[];
};

export const navGroups: NavGroup[] = [
  {
    title: "Knowledge",
    items: [
      { title: "Profiles", href: "/knowledge/profiles", icon: BookOpen },
      { title: "Documents", href: "/knowledge/documents", icon: FileText },
      { title: "Search", href: "/knowledge/search", icon: FileSearch },
      { title: "ICPs", href: "/knowledge/icps", icon: Target },
    ],
  },
  {
    title: "Leads",
    items: [
      { title: "Campaigns", href: "/leads/campaigns", icon: Filter },
      { title: "Businesses", href: "/leads/businesses", icon: Building2 },
    ],
  },
  {
    title: "Voice",
    items: [
      { title: "Dial", href: "/voice/dial", icon: Phone },
      { title: "Queue", href: "/voice/queue", icon: ListOrdered },
      { title: "Calls", href: "/voice/calls", icon: PhoneCall },
      { title: "Bookings", href: "/voice/bookings", icon: CalendarCheck },
    ],
  },
  {
    title: "Insights",
    items: [
      { title: "Funnel", href: "/insights/funnel", icon: LineChart },
      { title: "Segments", href: "/insights/segments", icon: Users },
      { title: "Digest", href: "/insights/digest", icon: Brain },
    ],
  },
  {
    title: "Settings",
    items: [
      { title: "Settings", href: "/settings", icon: Settings },
      { title: "Users", href: "/settings/users", icon: Users },
    ],
  },
];

export const homeSections = [
  {
    title: "Knowledge",
    description: "Company profiles, documents, search, and ICPs.",
    href: "/knowledge/profiles",
    icon: BookOpen,
  },
  {
    title: "Leads",
    description: "Campaigns and businesses from Scout discovery.",
    href: "/leads/campaigns",
    icon: Filter,
  },
  {
    title: "Voice",
    description: "Dial, queue, call logs, and bookings.",
    href: "/voice/dial",
    icon: Phone,
  },
  {
    title: "Insights",
    description: "Funnel, segments, and weekly digest.",
    href: "/insights/funnel",
    icon: LineChart,
  },
  {
    title: "Settings",
    description: "Workspace and runtime preferences.",
    href: "/settings",
    icon: Settings,
  },
] as const;

export { LayoutDashboard };
