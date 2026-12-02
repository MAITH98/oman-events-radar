import { HeroBackdrop } from "./HeroBackdrop";

/**
 * The hero card: Home's hero, every page header, the search and credits headers and the event page's header share
 * one frame — the hero radius, a hairline glass edge and the soft palette backdrop behind the content
 * (`isolate` keeps the backdrop's -z-10 inside the card). Padding and inner layout come in through `className`.
 */
export function HeroCard({ as: Tag = "section", className = "", children, ...aria }: {
  as?: "section" | "header";
  className?: string;
  children: React.ReactNode;
  "aria-labelledby"?: string;
}) {
  return (
    <Tag {...aria} className={`relative isolate rounded-hero border border-[var(--glass-edge)] ${className}`}>
      <HeroBackdrop />
      {children}
    </Tag>
  );
}
