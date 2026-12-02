import {
  isRouteErrorResponse,
  Link,
  Links,
  Meta,
  Outlet,
  Scripts,
  ScrollRestoration,
} from "react-router";
import { useEffect } from "react";

import type { Route } from "./+types/root";
import "./app.css";
import { SiteFooter } from "./shell/SiteFooter";
import { SiteHeader } from "./shell/SiteHeader";
import { INTRO_GATE, IntroSplash } from "./features/home/components/IntroSplash";
import { useI18n } from "./shared/i18n";
import { PREFS_GATE } from "./shared/preferences";

const BASE = import.meta.env.BASE_URL; // "/oman-events-radar/" on GitHub Pages

export const links: Route.LinksFunction = () => [
  { rel: "icon", type: "image/png", sizes: "48x48", href: `${BASE}favicon-48.png` },
  { rel: "apple-touch-icon", href: `${BASE}apple-touch-icon.png` },
  { rel: "preconnect", href: "https://fonts.googleapis.com" },
  { rel: "preconnect", href: "https://fonts.gstatic.com", crossOrigin: "anonymous" },
  {
    rel: "stylesheet",
    href: "https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Arabic:wght@200;300;400;500;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap",
  },
];

export function Layout({ children }: { children: React.ReactNode }) {
  const { t, lang, theme } = useI18n();
  // the language is shown: lift the pre-paint gate (see PREFS_GATE)
  useEffect(() => document.documentElement.removeAttribute("data-prefs-pending"), [lang]);
  return (
    // suppressHydrationWarning: PREFS_GATE may already have set the stored lang/dir/theme before hydration
    <html lang={lang} dir={t.dir} data-theme={theme} suppressHydrationWarning>
      <head>
        <meta charSet="utf-8" />
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <meta name="color-scheme" content={theme} />
        <script dangerouslySetInnerHTML={{ __html: PREFS_GATE }} />
        {/* static gate for the opening animation (see IntroSplash) */}
        <script dangerouslySetInnerHTML={{ __html: INTRO_GATE }} />
        <Meta />
        <Links />
      </head>
      <body>
        <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:start-4 focus:top-4 focus:z-10 focus:rounded focus:bg-surface focus:px-3 focus:py-2">
          {t.nav.skip}
        </a>
        {children}
        <ScrollRestoration />
        <Scripts />
      </body>
    </html>
  );
}

export default function App() {
  return (
    <>
      <IntroSplash />
      <SiteHeader />
      <main id="main" className="mx-auto max-w-7xl px-4 py-6 sm:py-10">
        <Outlet />
      </main>
      <SiteFooter />
    </>
  );
}

export function ErrorBoundary({ error }: Route.ErrorBoundaryProps) {
  const { t } = useI18n();
  let message = t.common.error;
  let details = t.common.unexpected;
  let stack: string | undefined;

  if (isRouteErrorResponse(error)) {
    message = error.status === 404 ? "404" : t.common.error;
    details = error.status === 404 ? t.common.notFound : error.statusText || details;
  } else if (import.meta.env.DEV && error && error instanceof Error) {
    details = error.message;
    stack = error.stack;
  }

  return (
    <main id="main" className="mx-auto max-w-4xl px-4 py-10">
      <h1 className="text-2xl font-semibold">{message}</h1>
      <p className="mt-1 text-muted">{details}</p>
      {stack && (
        <pre className="w-full whitespace-pre-wrap p-4 [overflow-wrap:anywhere]">
          <code>{stack}</code>
        </pre>
      )}
      <Link to="/calendar" className="mt-4 inline-block text-brand underline">{t.event.backHome}</Link>
    </main>
  );
}
