import React, { useEffect, useState } from 'react';

interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed'; platform: string }>;
}

// Non-sensitive UI preference only (no user / ERP data).
const DISMISS_KEY = 'pwaInstallDismissedAt';
const DISMISS_DAYS = 14;

const recentlyDismissed = (): boolean => {
  const at = Number(localStorage.getItem(DISMISS_KEY) || 0);
  return at > 0 && Date.now() - at < DISMISS_DAYS * 24 * 60 * 60 * 1000;
};

const isStandalone = (): boolean =>
  window.matchMedia('(display-mode: standalone)').matches ||
  (window.navigator as Navigator & { standalone?: boolean }).standalone === true;

/**
 * Mobile "Install app" prompt (Chrome / Android) and "new version available"
 * notice for the PWA. Purely presentational: it does not touch auth or data.
 */
const PwaInstallBanner: React.FC = () => {
  const [installPrompt, setInstallPrompt] = useState<BeforeInstallPromptEvent | null>(null);
  const [updateWaiting, setUpdateWaiting] = useState<ServiceWorker | null>(null);
  const [applyingUpdate, setApplyingUpdate] = useState(false);

  useEffect(() => {
    const handleBeforeInstall = (e: Event) => {
      e.preventDefault();
      if (!isStandalone() && !recentlyDismissed()) {
        setInstallPrompt(e as BeforeInstallPromptEvent);
      }
    };
    const handleInstalled = () => setInstallPrompt(null);
    const handleSwUpdate = (e: Event) => {
      const sw = (e as CustomEvent<ServiceWorker>).detail;
      if (sw) setUpdateWaiting(sw);
    };

    window.addEventListener('beforeinstallprompt', handleBeforeInstall);
    window.addEventListener('appinstalled', handleInstalled);
    window.addEventListener('pwa-update-available', handleSwUpdate);

    // Catch an update that was already waiting before this component mounted.
    if ('serviceWorker' in navigator && navigator.serviceWorker.controller) {
      navigator.serviceWorker
        .getRegistration()
        .then((reg) => { if (reg?.waiting) setUpdateWaiting(reg.waiting); })
        .catch(() => undefined);
    }

    return () => {
      window.removeEventListener('beforeinstallprompt', handleBeforeInstall);
      window.removeEventListener('appinstalled', handleInstalled);
      window.removeEventListener('pwa-update-available', handleSwUpdate);
    };
  }, []);

  const handleInstall = async () => {
    if (!installPrompt) return;
    const promptEvent = installPrompt;
    setInstallPrompt(null);
    await promptEvent.prompt();
    const choice = await promptEvent.userChoice;
    if (choice.outcome === 'dismissed') {
      localStorage.setItem(DISMISS_KEY, String(Date.now()));
    }
  };

  const handleDismiss = () => {
    localStorage.setItem(DISMISS_KEY, String(Date.now()));
    setInstallPrompt(null);
  };

  const handleApplyUpdate = () => {
    if (!updateWaiting || applyingUpdate) return;
    setApplyingUpdate(true);
    // The worker activates, `controllerchange` fires and index.tsx reloads once.
    updateWaiting.postMessage({ type: 'SKIP_WAITING' });
  };

  if (updateWaiting) {
    return (
      <div
        role="status"
        className="no-print fixed left-3 right-3 sm:left-auto sm:right-4 sm:w-96 z-[60] flex items-center justify-between gap-3 rounded-xl bg-gray-900 text-white px-4 py-3 shadow-xl"
        style={{ bottom: 'calc(0.75rem + env(safe-area-inset-bottom))' }}
      >
        <span className="text-sm">A new version of the ERP is available.</span>
        <div className="flex items-center gap-1 flex-shrink-0">
          <button
            type="button"
            onClick={() => setUpdateWaiting(null)}
            className="min-h-[40px] px-3 rounded-lg text-sm text-gray-300 hover:text-white"
          >
            Later
          </button>
          <button
            type="button"
            onClick={handleApplyUpdate}
            disabled={applyingUpdate}
            className="min-h-[40px] px-4 rounded-lg bg-white text-gray-900 text-sm font-semibold hover:bg-gray-100 disabled:opacity-60"
          >
            {applyingUpdate ? 'Updating…' : 'Update'}
          </button>
        </div>
      </div>
    );
  }

  if (!installPrompt) return null;

  return (
    <div
      className="no-print md:hidden fixed left-3 right-3 z-[60] flex items-center justify-between gap-2 rounded-xl bg-white text-gray-800 pl-3 pr-1.5 py-2 shadow-xl border border-gray-200"
      style={{ bottom: 'calc(0.75rem + env(safe-area-inset-bottom))' }}
    >
      <div className="flex items-center gap-2.5 min-w-0">
        <img src="/icons/icon-192.png" alt="" className="w-9 h-9 rounded-lg flex-shrink-0" />
        <div className="min-w-0">
          <div className="text-sm font-semibold text-gray-900 truncate">Install MS ERP</div>
          <div className="text-xs text-gray-500 truncate">Open it from your home screen</div>
        </div>
      </div>
      <div className="flex items-center flex-shrink-0">
        <button
          type="button"
          onClick={handleInstall}
          className="min-h-[40px] px-4 rounded-lg bg-[#009746] text-white text-sm font-semibold hover:bg-green-700"
        >
          Install
        </button>
        <button
          type="button"
          onClick={handleDismiss}
          className="w-10 h-10 flex items-center justify-center text-gray-400 hover:text-gray-600 text-xl leading-none"
          aria-label="Dismiss install prompt"
        >
          ×
        </button>
      </div>
    </div>
  );
};

export default PwaInstallBanner;
