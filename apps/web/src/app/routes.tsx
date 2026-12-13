import { isRouteErrorResponse, useRouteError, type RouteObject } from 'react-router';

import { ErrorState } from '../components/layout/states';
import { BootSplash } from './BootSplash';
import { GuestOnly, OnboardingGate, RequireAuth } from './guards';

function RouteError() {
  const error = useRouteError();
  const title = isRouteErrorResponse(error)
    ? `${error.status} ${error.statusText}`
    : 'This page failed to load';
  return (
    <div className="mx-auto max-w-lg px-6 py-24">
      <ErrorState title={title} error={error} onRetry={() => window.location.reload()} />
    </div>
  );
}

const page =
  <K extends string>(load: () => Promise<Record<K, React.ComponentType>>, name: K) =>
  async () => ({ Component: (await load())[name] });

const devRoutes: RouteObject[] = import.meta.env.DEV
  ? [
      { path: '/dev/tokens', lazy: page(() => import('../dev/TokensPage'), 'default') },
      { path: '/dev/components', lazy: page(() => import('../dev/ComponentsPage'), 'default') },
    ]
  : [];

export const routes: RouteObject[] = [
  {
    HydrateFallback: BootSplash,
    errorElement: <RouteError />,
    children: [
      {
        element: <GuestOnly />,
        children: [
          { path: '/login', lazy: page(() => import('../pages/auth/LoginPage'), 'default') },
          { path: '/register', lazy: page(() => import('../pages/auth/RegisterPage'), 'default') },
        ],
      },
      {
        element: <RequireAuth />,
        children: [
          { path: '/onboarding', lazy: page(() => import('../pages/OnboardingPage'), 'default') },
          {
            element: <OnboardingGate />,
            children: [
              {
                // The shell (sidebar, menus, popovers, palette) is its own chunk: /login and
                // /register never load it.
                lazy: page(() => import('../shell/AppShell'), 'AppShell'),
                errorElement: <RouteError />,
                children: [
                  { index: true, lazy: page(() => import('../pages/DashboardPage'), 'default') },
                  { path: '/wallets', lazy: page(() => import('../pages/WalletsPage'), 'default') },
                  {
                    path: '/wallets/:walletId',
                    lazy: page(() => import('../pages/WalletDetailPage'), 'default'),
                  },
                  {
                    path: '/transactions',
                    lazy: page(() => import('../pages/TransactionsPage'), 'default'),
                  },
                  { path: '/budgets', lazy: page(() => import('../pages/BudgetsPage'), 'default') },
                  { path: '/goals', lazy: page(() => import('../pages/GoalsPage'), 'default') },
                  {
                    path: '/recurring',
                    lazy: page(() => import('../pages/RecurringPage'), 'default'),
                  },
                  {
                    path: '/analytics',
                    lazy: page(() => import('../pages/AnalyticsPage'), 'default'),
                  },
                  {
                    path: '/insights',
                    lazy: page(() => import('../pages/InsightsPage'), 'default'),
                  },
                  {
                    path: '/model-health',
                    lazy: page(() => import('../pages/ModelHealthPage'), 'default'),
                  },
                  {
                    path: '/settings',
                    lazy: page(() => import('../pages/SettingsPage'), 'default'),
                  },
                ],
              },
            ],
          },
        ],
      },
      ...devRoutes,
      { path: '*', lazy: page(() => import('../pages/NotFoundPage'), 'default') },
    ],
  },
];
