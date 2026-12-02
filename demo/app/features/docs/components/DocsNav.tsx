import { NavLink, useLocation } from "react-router";
import { MenuButton, menuItemClass } from "../../../shared/ui/MenuButton";
import { useDocsI18n } from "../i18n";
import { DOCS_PAGES } from "../reference";

function isCurrent(pathname: string, to: string) {
  return to === "/docs" ? pathname === "/docs" || pathname === "/docs/" : pathname.startsWith(to);
}

/** Sidebar from sm up; a full-width dropdown on phones (see mobile-layout rule). */
export function DocsNav() {
  const { pathname } = useLocation();
  const { d, lang } = useDocsI18n();
  const current = DOCS_PAGES.find((p) => isCurrent(pathname, p.to)) ?? DOCS_PAGES[0];

  // the sidebar marks the current page as a raised chip; the phone list uses the shared menu rows
  const link = (p: (typeof DOCS_PAGES)[number], mobile: boolean) => {
    const on = isCurrent(pathname, p.to);
    return (
      <NavLink to={p.to} end={p.to === "/docs"} aria-current={on ? "page" : undefined}
        className={mobile ? menuItemClass(on) : `flex min-h-11 items-center rounded-lg px-3 text-sm ${on ? "neu-raised font-semibold text-ink" : "text-muted hover:text-ink"}`}>
        {p.label[lang]}
      </NavLink>
    );
  };

  return (
    <>
      <MenuButton className="sm:hidden" label={<><span className="text-muted">{d.docs}: </span>{current.label[lang]}</>}>
        <nav aria-label={d.documentation}>
          <ul>{DOCS_PAGES.map((p) => <li key={p.to}>{link(p, true)}</li>)}</ul>
        </nav>
      </MenuButton>

      <nav aria-label={d.documentation} className="sticky top-6 hidden sm:block">
        <ul className="space-y-0.5">{DOCS_PAGES.map((p) => <li key={p.to}>{link(p, false)}</li>)}</ul>
      </nav>
    </>
  );
}
