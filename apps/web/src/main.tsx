import React from 'react';
import { createRoot } from 'react-dom/client';
import { QueryClientProvider } from '@tanstack/react-query';
import { queryClient } from '@/lib/query';
import { ApiProvider } from '@/lib/api';
import { App } from '@/App';
import { trackUnsavedInput, whenFree } from '@/lib/appUpdate';
import { applyStoredTheme } from '@/lib/theme';
import { watchPhoneClass } from '@/lib/useIsMobile';
import { registerSW } from 'virtual:pwa-register';
import '@/styles/tokens.css';
import 'react-mosaic-component/react-mosaic-component.css';
import '@xterm/xterm/css/xterm.css';
import '@/styles/global.css';
import '@/styles/design.css';
import '@/styles/mobile.css';

applyStoredTheme();
watchPhoneClass();

const unsaved = trackUnsavedInput();

const updateSW = registerSW({
  immediate: true,
  onRegisteredSW(_swUrl, registration) {
    if (registration) {
      setInterval(() => void registration.update(), 60_000);
    }
  },
  onNeedRefresh() {
    whenFree(unsaved, () => void updateSW(true));
  },
});

const el = document.getElementById('root');
if (!el) throw new Error('#root not found');

createRoot(el).render(
  <React.StrictMode>
    <QueryClientProvider client={queryClient}>
      <ApiProvider>
        <App />
      </ApiProvider>
    </QueryClientProvider>
  </React.StrictMode>,
);
