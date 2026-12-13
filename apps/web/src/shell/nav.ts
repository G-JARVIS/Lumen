import {
  Activity,
  ArrowLeftRight,
  ChartColumnBig,
  LayoutDashboard,
  PiggyBank,
  Repeat,
  Settings,
  Sparkles,
  Target,
  Wallet,
  type LucideIcon,
} from 'lucide-react';

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  /** Extra words the command palette matches on. */
  keywords?: string[];
  /** Only the demo account may open it (the API refuses everyone else). */
  demoOnly?: boolean;
}

export const NAV_ITEMS: NavItem[] = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard, keywords: ['home', 'overview'] },
  { to: '/wallets', label: 'Wallets', icon: Wallet, keywords: ['accounts', 'transfer', 'balance'] },
  {
    to: '/transactions',
    label: 'Transactions',
    icon: ArrowLeftRight,
    keywords: ['ledger', 'spend'],
  },
  { to: '/budgets', label: 'Budgets', icon: PiggyBank, keywords: ['limits'] },
  { to: '/goals', label: 'Goals', icon: Target, keywords: ['savings'] },
  { to: '/recurring', label: 'Recurring', icon: Repeat, keywords: ['subscriptions', 'bills'] },
  {
    to: '/analytics',
    label: 'Analytics',
    icon: ChartColumnBig,
    keywords: ['charts', 'flows', 'trends'],
  },
  { to: '/insights', label: 'Insights', icon: Sparkles, keywords: ['anomalies', 'alerts', 'ai'] },
  {
    to: '/model-health',
    label: 'Model health',
    icon: Activity,
    keywords: ['drift', 'calibration', 'accuracy', 'ml', 'versions'],
    demoOnly: true,
  },
  { to: '/settings', label: 'Settings', icon: Settings, keywords: ['theme', 'account', 'profile'] },
];

/** The pages this account can open. */
export const navItemsFor = (user: { is_demo: boolean } | null): NavItem[] =>
  NAV_ITEMS.filter((item) => !item.demoOnly || user?.is_demo);

/** Bottom tab bar (below 640px): Home, Transactions, Add, Insights, More. */
export const MOBILE_TABS = ['/', '/transactions', '/insights'] as const;
