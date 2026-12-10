/*
 * Copyright (c) 2026 Gandharva. All Rights Reserved.
 * Proprietary and confidential. See LICENSE in the repository root.
 */
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';

import './index.css';
import { App } from './App';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
