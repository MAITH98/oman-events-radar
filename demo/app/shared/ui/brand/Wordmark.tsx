import { Link } from "react-router";
import { useI18n } from "../../i18n";
import { LogoMark } from "./RadarMark";

/**
 * The site's mark as a link home: the ØER logo over the brand name in small caps. Shared by the header and the
 * footer, which differ only in logo size and alignment (`logoClassName`, `className`). The name is real text and
 * the link's accessible name says where it goes; the trailing letter space is trimmed in English so the caps centre.
 */
export function Wordmark({ logoClassName, className = "" }: { logoClassName: string; className?: string }) {
  const { t } = useI18n();
  return (
    <Link to="/" className={`flex min-h-11 flex-col items-center justify-center gap-0.5 ${className}`} aria-label={t.nav.homeLink}>
      <LogoMark glow={false} className={logoClassName} />
      <span className="whitespace-nowrap text-xs font-medium uppercase leading-none tracking-[0.18em] text-muted ltr:-me-[0.18em] rtl:tracking-normal">
        {t.nav.brand}
      </span>
    </Link>
  );
}
