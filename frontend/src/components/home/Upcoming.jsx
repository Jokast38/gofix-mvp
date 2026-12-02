import { Camera } from "lucide-react";
import { useConfig } from "@/hooks/usePublic";
import { useI18n } from "@/i18n";

// Innovations whose feature flag is still off: shown as "coming soon" (the card disappears once the flag is on).
export const UPCOMING = [
  { key: "vision", icon: Camera, color: "var(--brand-pink)" },
];

function UpcomingCard({ item }) {
  const { t } = useI18n();
  const Icon = item.icon;
  return (
    <li className="gf-card p-4 flex items-start gap-3 min-w-0" data-testid={`upcoming-${item.key}`}>
      <span className="grid place-items-center h-11 w-11 shrink-0 rounded-xl" style={{ color: item.color, background: `color-mix(in srgb, ${item.color} 14%, transparent)` }}>
        <Icon size={22} strokeWidth={1.6} aria-hidden="true" />
      </span>
      <span className="min-w-0">
        <span className="flex flex-wrap items-center gap-2">
          <span className="font-extrabold" dir="ltr">{t(`upcoming.${item.key}.title`)}</span>
          <span className="rounded-full bg-brand-orange/15 border border-brand-orange/50 px-2 py-0.5 text-[10px] font-extrabold text-brand-orange">{t("upcoming.soon")}</span>
        </span>
        <span className="block mt-1 text-xs text-muted-foreground">{t(`upcoming.${item.key}.text`)}</span>
      </span>
    </li>
  );
}

function useUpcoming() {
  const { flag } = useConfig();
  return UPCOMING.filter((u) => !flag(u.key));
}

export function UpcomingSection() {
  const { t } = useI18n();
  const items = useUpcoming();
  if (!items.length) return null;
  return (
    <section className="mt-10" aria-labelledby="upcoming-title" data-testid="upcoming-section">
      <p className="gf-eyebrow">{t("upcoming.eyebrow")}</p>
      <h2 id="upcoming-title" className="mt-1 text-xl sm:text-2xl font-extrabold">{t("upcoming.title")}</h2>
      <p className="mt-1 text-sm text-muted-foreground">{t("upcoming.subtitle")}</p>
      <ul className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{items.map((u) => <UpcomingCard key={u.key} item={u} />)}</ul>
    </section>
  );
}

export function UpcomingTeaser({ keys }) {
  const items = useUpcoming().filter((u) => keys.includes(u.key));
  if (!items.length) return null;
  return <ul className="grid gap-3 sm:grid-cols-2" data-testid="upcoming-teaser">{items.map((u) => <UpcomingCard key={u.key} item={u} />)}</ul>;
}
