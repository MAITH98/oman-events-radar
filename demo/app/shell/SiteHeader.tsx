import { useI18n } from "../shared/i18n";
import { setPrefs } from "../shared/preferences";
import { Button } from "../shared/ui/Button";
import { Wordmark } from "../shared/ui/brand/Wordmark";
import { PillNav } from "../shared/ui/PillNav";

// App-shell composition (like the footer): may use features and shared code.

/** Theme and language switches: round raised buttons at the header's end edge. */
function PrefsSwitches() {
  const { t, lang, theme } = useI18n();
  return (
    <div className="flex items-center gap-2">
      <Button shape="icon" onClick={() => setPrefs({ theme: theme === "dark" ? "light" : "dark" })} aria-label={theme === "dark" ? t.nav.toLight : t.nav.toDark}>
        {theme === "dark" ? (
          <svg aria-hidden="true" viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2">
            <circle cx="12" cy="12" r="4" />
            <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
          </svg>
        ) : (
          <svg aria-hidden="true" viewBox="0 0 24 24" className="h-4 w-4" fill="none" stroke="currentColor" strokeWidth="2">
            <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
          </svg>
        )}
      </Button>
      {/* visible code (AR / EN) stays inside the accessible name; the full phrase is in the target language */}
      <Button shape="icon" onClick={() => setPrefs({ lang: lang === "en" ? "ar" : "en" })} className="tracking-wider"
        aria-label={`${t.nav.switchLang} — ${t.nav.switchLangLabel}`} lang={lang === "en" ? "ar" : "en"}>
        <span dir="ltr">{t.nav.switchLang}</span>
      </Button>
    </div>
  );
}

/** Sticky site header: wordmark · main navigation (a dropdown on phones) · theme and language. */
export function SiteHeader() {
  const { t } = useI18n();
  return (
    <header className="sticky top-0 z-40 border-b border-[var(--glass-edge)] bg-canvas/85 backdrop-blur-md supports-[backdrop-filter]:bg-canvas/70">
      <div className="mx-auto grid max-w-7xl grid-cols-[1fr_auto] items-center gap-x-4 gap-y-2 px-4 py-3 sm:grid-cols-[1fr_auto_1fr]">
        <Wordmark logoClassName="h-12 w-auto sm:h-16" className="justify-self-start" />
        <div className="col-span-2 row-start-2 sm:col-span-1 sm:col-start-2 sm:row-start-1">
          <PillNav
            label={t.nav.main}
            other={t.nav.menu}
            items={[
              { to: "/", label: t.nav.home },
              { to: "/calendar", label: t.nav.calendar, also: ["/events"] },
              { to: "/changes", label: t.nav.changes },
              { to: "/docs", label: t.nav.api },
            ]}
          />
        </div>
        <div className="justify-self-end">
          <PrefsSwitches />
        </div>
      </div>
    </header>
  );
}
