/*
 * Copyright (c) 2026 Gandharva. All Rights Reserved.
 * Proprietary and confidential. See LICENSE in the repository root.
 */
import { createBrowserRouter, RouterProvider } from 'react-router';

import { AppProviders } from './app/providers';
import { routes } from './app/routes';

const router = createBrowserRouter(routes);

export function App() {
  return (
    <AppProviders>
      <RouterProvider router={router} />
    </AppProviders>
  );
}
