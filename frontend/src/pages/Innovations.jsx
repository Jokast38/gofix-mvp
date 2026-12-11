// The 7 GoFix innovations (cahier « 7 innovations »): one entry per brick, in the side menu and on /innovations.
// Each entry opens the feature when the visitor can use it, otherwise its presentation on this page.
import { useEffect } from "react";
import { Link, useLocation } from "react-router-dom";
import { BriefcaseBusiness, Camera, GraduationCap, IdCard, Mic, ShieldCheck, Sparkles } from "lucide-react";
import { PageHeader } from "@/components/common/PageSkeleton";
import { useAuth } from "@/hooks/AuthProvider";
import { useConfig } from "@/hooks/usePublic";
import { useI18n } from "@/i18n";
import { ui } from "@/lib/ui";

const BRICKS = [
  { key: "ai_match", flag: "ai_match", icon: Sparkles, color: "var(--brand-pink)", to: () => "/match", text: "innovations" },
  { key: "trust", flag: "trust_score", icon: ShieldCheck, color: "var(--brand-electric)", to: () => "/search", text: "innovations", cta: "seeProfiles" },
  { key: "voice", flag: "voice", icon: Mic, color: "var(--brand-orange)", to: () => "/match?voice=1" },
  { key: "vision", flag: "vision", icon: Camera, color: "var(--brand-pink)", to: () => "/vision" },
  { key: "passport", flag: "passport", icon: IdCard, color: "var(--brand-violet)", pro: true, to: (pro) => (pro ? "/account/passport" : "/pro/join") },
  { key: "pro_ai", flag: "pro_ai", icon: BriefcaseBusiness, color: "var(--brand-electric)", pro: true, to: (pro) => (pro ? "/pro-ai" : "/pro/join") },
  { key: "edu_ai", flag: "edu_ai", icon: GraduationCap, color: "var(--brand-violet)", to: () => "/academy/tests" },
];

/** The bricks switched on in the back-office, each with its title, text and destination for this visitor. */
export function useInnovations() {
  const { flag } = useConfig();
  const { user } = useAuth();
  const { t } = useI18n();
  const isPro = Boolean(user && (user.roles.includes("professional") || user.roles.includes("teacher")));
  return BRICKS.filter((b) => flag(b.flag)).map((b) => {
    const ns = b.text || "upcoming";
    return { ...b, title: t(`${ns}.${b.key}.title`), description: t(`${ns}.${b.key}.text`), href: b.to(isPro), proOnly: b.pro && !isPro };
  });
}

export default function Innovations() {
  const { t } = useI18n();
  const items = useInnovations();
  const { hash } = useLocation();
  useEffect(() => {  // /innovations#passport (menu, for a visitor who is not a pro): show that brick
    if (hash) document.getElementById(hash.slice(1))?.scrollIntoView({ block: "start" });
  }, [hash, items.length]);
  return (
    <div className={`${ui.container} max-w-4xl py-6 sm:py-10`} data-testid="innovations-page">
      <PageHeader eyebrow="GoFix" title={t("innovations.title")} subtitle={t("innovations.subtitle")} />
      <ul className="mt-2 grid gap-3 sm:grid-cols-2">
        {items.map((b) => {
          const Icon = b.icon;
          return (
            <li key={b.key} id={b.key} className="gf-card p-4 flex flex-col gap-3 min-w-0 scroll-mt-24" data-testid={`innovation-${b.key}`}>
              <div className="flex items-start gap-3">
                <span className="grid place-items-center h-11 w-11 shrink-0 rounded-xl" style={{ color: b.color, background: `color-mix(in srgb, ${b.color} 14%, transparent)` }}>
                  <Icon size={22} strokeWidth={1.6} aria-hidden="true" />
                </span>
                <span className="min-w-0">
                  <span className="block font-extrabold" dir="ltr">{b.title}</span>
                  <span className="mt-1 block text-sm text-muted-foreground">{b.description}</span>
                  {b.pro && <span className="mt-2 inline-block rounded-full bg-secondary px-2 py-0.5 text-[11px] font-bold">{t("innovations.forPros")}</span>}
                </span>
              </div>
              <Link to={b.href} className={`${b.proOnly ? ui.btnOutline : ui.btnGradient} mt-auto self-start`} data-testid={`innovation-open-${b.key}`}>
                {b.proOnly ? t("innovations.proJoin") : t(`innovations.${b.cta || "open"}`)}
              </Link>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
