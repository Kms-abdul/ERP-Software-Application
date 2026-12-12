import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import "./index.css";
import { SchoolProvider } from "./contexts/SchoolContext";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <SchoolProvider>
    <App />
  </SchoolProvider>
);

// PWA: register the static-asset service worker (production builds only).
if (import.meta.env.PROD && "serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    // Only reload when an EXISTING worker is replaced by a newer one (after the
    // user accepts the update prompt). The very first install must not reload
    // the page, or a half-filled form could be lost.
    const hadController = !!navigator.serviceWorker.controller;
    let refreshing = false;
    navigator.serviceWorker.addEventListener("controllerchange", () => {
      if (!hadController || refreshing) return;
      refreshing = true;
      window.location.reload();
    });

    const announce = (worker: ServiceWorker) =>
      window.dispatchEvent(new CustomEvent("pwa-update-available", { detail: worker }));

    navigator.serviceWorker
      .register("/sw.js", { updateViaCache: "none" })
      .then((registration) => {
        if (registration.waiting && navigator.serviceWorker.controller) {
          announce(registration.waiting);
        }
        registration.addEventListener("updatefound", () => {
          const installing = registration.installing;
          if (!installing) return;
          installing.addEventListener("statechange", () => {
            if (installing.state === "installed" && navigator.serviceWorker.controller) {
              announce(installing);
            }
          });
        });
        // Installed apps can stay open for days: check for a new deployment hourly.
        window.setInterval(() => registration.update().catch(() => undefined), 60 * 60 * 1000);
      })
      .catch(() => undefined);
  });
}
