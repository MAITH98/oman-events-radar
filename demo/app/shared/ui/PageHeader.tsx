import { Eyebrow } from "./Eyebrow";
import { HeroCard } from "./HeroCard";

/**
 * The one page header, in Home's language: a hero card holding the eyebrow → H1 → lead, using the card's full
 * width; `children` (page actions) sit at its end edge, below on phones.
 * Every route except Home starts with it, so titles, intros and spacing match site-wide.
 */
export function PageHeader({ eyebrow, title, lead, children }: { eyebrow?: string; title: React.ReactNode; lead?: React.ReactNode; children?: React.ReactNode }) {
  return (
    <HeroCard as="header" className="px-5 py-8 sm:px-10 sm:py-10">
      <div className="flex flex-wrap items-end justify-between gap-x-8 gap-y-5">
        <div className="min-w-0 flex-1 basis-[28rem]">
          {eyebrow && <Eyebrow className="mb-3">{eyebrow}</Eyebrow>}
          <h1 className="text-h1 text-ink [overflow-wrap:anywhere]">{title}</h1>
          {lead && <p className="mt-3 text-lead text-muted">{lead}</p>}
        </div>
        {children && <div className="shrink-0">{children}</div>}
      </div>
    </HeroCard>
  );
}
