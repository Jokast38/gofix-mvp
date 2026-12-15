// Landing page for professionals (/pros): why GoFix, how it works, plans, pro FAQ, then the sign-up (/pro/join).
// Innovation cards follow their back-office flags; plans and FAQ come from the API, so the page never contradicts them.
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowRight, BadgeCheck, BriefcaseBusiness, Check, GraduationCap, IdCard, Inbox, MessagesSquare, Rocket, ShieldCheck, Sparkles,
} from "lucide-react";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { RocketTitle } from "@/components/home/RocketTitle";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/AuthProvider";
import { useConfig, useFaq } from "@/hooks/usePublic";
import { useI18n, useLocalized } from "@/i18n";
import { formatDA } from "@/lib/format";
import { ui } from "@/lib/ui";
import { billingService } from "@/services/marketplaceService";

const BENEFITS = [
  { key: "requests", icon: Inbox, color: "var(--brand-electric)" },
  { key: "match", icon: Sparkles, color: "var(--brand-pink)", flag: "ai_match" },
  { key: "trust", icon: ShieldCheck, color: "var(--brand-electric)", flag: "trust_score" },
  { key: "verified", icon: BadgeCheck, color: "var(--brand-violet)" },
  { key: "tools", icon: MessagesSquare, color: "var(--brand-orange)" },
  { key: "pro_ai", icon: BriefcaseBusiness, color: "var(--brand-electric)", flag: "pro_ai" },
  { key: "passport", icon: IdCard, color: "var(--brand-violet)", flag: "passport" },
];

function Section({ id, eyebrow, title, subtitle, children, className = "" }) {
  return (
    <section className={`${ui.container} py-12 sm:py-16 ${className}`} aria-labelledby={id}>
      {eyebrow && <p className="gf-eyebrow text-center">{eyebrow}</p>}
      <h2 id={id} className="mt-2 text-center text-2xl sm:text-3xl font-extrabold">{title}</h2>
      {subtitle && <p className="mx-auto mt-3 max-w-2xl text-center text-sm sm:text-base text-muted-foreground">{subtitle}</p>}
      <div className="mt-8 sm:mt-10">{children}</div>
    </section>
  );
}

function Ctas({ center = true, testId }) {
  const { t } = useI18n();
  const { user } = useAuth();
  const isPro = Boolean(user && (user.roles.includes("professional") || user.roles.includes("teacher")));
  return (
    <div className={`flex flex-col sm:flex-row gap-3 ${center ? "justify-center" : ""}`}>
      {isPro
        ? <Link to="/dashboard" className={ui.btnGradient} data-testid={`${testId}-dashboard`}>{t("proLanding.ctaDashboard")}<ArrowRight size={18} className="rtl:rotate-180" /></Link>
        : <Link to="/pro/join" className={ui.btnGradient} data-testid={`${testId}-join`}><Rocket size={18} />{t("proLanding.ctaJoin")}</Link>}
      <Link to="/pricing?audience=professional" className={ui.btnOutline} data-testid={`${testId}-plans`}>{t("proLanding.ctaPlans")}</Link>
    </div>
  );
}

function Plans() {
  const { t, lang } = useI18n();
  const loc = useLocalized();
  const { data, isLoading } = useQuery({ queryKey: ["plans"], queryFn: () => billingService.plans(), staleTime: 60_000 });
  const items = (data || []).filter((p) => p.audience === "professional");
  if (isLoading) return <div className="grid gap-4 md:grid-cols-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-56 rounded-2xl" />)}</div>;
  if (!items.length) return null;
  return (
    <>
      <div className={`grid gap-4 ${items.length > 2 ? "md:grid-cols-3" : "md:grid-cols-2"}`}>
        {items.map((p) => {
          const featured = p.tier === "premium";
          const perks = p[`perks_${lang}`]?.length ? p[`perks_${lang}`] : p.perks_fr || [];
          return (
            <article key={p.key} className={`gf-card p-6 flex flex-col ${featured ? "gf-gradient-border" : ""}`} data-testid={`pros-plan-${p.tier}`}>
              <h3 className="text-xl font-extrabold">{loc(p)}</h3>
              <p className="mt-3 text-3xl font-extrabold">
                {p.tier === "free" ? t("pricing.free") : p.price_da ? formatDA(p.price_da) : <span className="text-lg text-muted-foreground">{t("pricing.tbd")}</span>}
                {p.tier !== "free" && p.price_da ? <span className="text-sm font-semibold text-muted-foreground"> {t("pricing.per", { days: p.duration_days })}</span> : null}
              </p>
              <ul className="mt-4 space-y-2 text-sm flex-1">
                {perks.map((perk) => <li key={perk} className="flex gap-2"><Check size={16} className="text-brand-electric shrink-0 mt-0.5" />{perk}</li>)}
              </ul>
            </article>
          );
        })}
      </div>
      <div className="mt-6 text-center">
        <Link to="/pricing?audience=professional" className={ui.btnOutline} data-testid="pros-plans-all">{t("proLanding.plansAll")}<ArrowRight size={16} className="rtl:rotate-180" /></Link>
      </div>
    </>
  );
}

function ProFaq() {
  const { t, lang } = useI18n();
  const loc = useLocalized();
  const { data } = useFaq(lang);
  const entries = (data || []).filter((e) => e.category === "pro" || ["Qu'est-ce que PRO AI ?", "Qu'est-ce que le PASSPORT GoFix ?"].includes(e.question_fr));
  if (!entries.length) return null;
  return (
    <Section id="pros-faq-title" title={t("proLanding.faqTitle")}>
      <Accordion type="single" collapsible className="gf-card px-4 mx-auto max-w-3xl" data-testid="pros-faq">
        {entries.map((e, i) => (
          <AccordionItem key={e.id || e.question_fr} value={`q-${i}`} className="last:border-0">
            <AccordionTrigger className="text-start font-bold min-h-[52px]">{loc(e, "question")}</AccordionTrigger>
            <AccordionContent className="text-muted-foreground leading-relaxed" lang={e[`answer_${lang}`] ? lang : "fr"}>{loc(e, "answer")}</AccordionContent>
          </AccordionItem>
        ))}
      </Accordion>
      <div className="mt-6 text-center"><Link to="/faq" className="text-sm font-bold text-brand-electric underline-offset-4 hover:underline">{t("proLanding.faqAll")}</Link></div>
    </Section>
  );
}

export default function Pros() {
  const { t } = useI18n();
  const { flag } = useConfig();
  const benefits = BENEFITS.filter((b) => !b.flag || flag(b.flag));
  return (
    <div data-testid="pros-page">
      {/* Hero */}
      <section className={`${ui.container} pt-10 sm:pt-16 pb-6 text-center`}>
        <span className="inline-block rounded-full border border-brand-electric/30 bg-brand-electric/10 px-4 py-1.5 gf-eyebrow gf-fade-up">{t("proLanding.badge")}</span>
        <p className="mt-6 gf-eyebrow">{t("proLanding.eyebrow")}</p>
        <div className="mt-2 gf-fade-up">
          <RocketTitle className="text-3xl sm:text-5xl lg:text-6xl font-extrabold leading-tight" testId="pros-hero-title">
            {t("proLanding.titleStart")}<span className="gf-gradient-text">{t("proLanding.titleHighlight")}</span>
          </RocketTitle>
        </div>
        <p className="mt-5 mx-auto max-w-2xl text-sm sm:text-lg text-muted-foreground gf-fade-up">{t("proLanding.subtitle")}</p>
        <div className="mt-8 gf-fade-up"><Ctas testId="pros-hero" /></div>
        <ul className="mt-10 grid grid-cols-2 md:grid-cols-4 gap-3 border-t border-border pt-8" data-testid="pros-points">
          {t("proLanding.points").map((p) => (
            <li key={p} className="flex items-center justify-center gap-2 text-xs sm:text-sm font-semibold">
              <Check size={16} className="shrink-0 text-brand-electric" aria-hidden="true" />{p}
            </li>
          ))}
        </ul>
      </section>

      {/* Benefits */}
      <Section id="pros-benefits-title" eyebrow={t("proLanding.benefitsEyebrow")} title={t("proLanding.benefitsTitle")}>
        <ul className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {benefits.map((b) => {
            const Icon = b.icon;
            return (
              <li key={b.key} className="gf-card gf-card-hover p-5 min-w-0" data-testid={`pros-benefit-${b.key}`}>
                <span className="grid place-items-center h-11 w-11 rounded-xl" style={{ color: b.color, background: `color-mix(in srgb, ${b.color} 14%, transparent)` }}>
                  <Icon size={22} strokeWidth={1.6} aria-hidden="true" />
                </span>
                <h3 className="mt-4 text-lg font-bold">{t(`proLanding.benefits.${b.key}.t`)}</h3>
                <p className="mt-1 text-sm text-muted-foreground">{t(`proLanding.benefits.${b.key}.d`)}</p>
              </li>
            );
          })}
        </ul>
      </Section>

      {/* How it works */}
      <Section id="pros-steps-title" eyebrow={t("proLanding.stepsEyebrow")} title={t("proLanding.stepsTitle")}>
        <ol className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {t("proLanding.steps").map((s, i) => (
            <li key={s.t} className="gf-card p-5" data-testid={`pros-step-${i + 1}`}>
              <span className="grid place-items-center h-10 w-10 rounded-full gf-gradient-bg font-extrabold text-[#070911]">{i + 1}</span>
              <h3 className="mt-4 text-lg font-bold">{s.t}</h3>
              <p className="mt-1 text-sm text-muted-foreground">{s.d}</p>
            </li>
          ))}
        </ol>
      </Section>

      {/* Teachers */}
      <div className={ui.container}>
        <section className="gf-card gf-gradient-border p-6 sm:p-8 flex flex-col sm:flex-row sm:items-center gap-5" aria-labelledby="pros-teachers-title" data-testid="pros-teachers">
          <span className="grid place-items-center h-14 w-14 shrink-0 rounded-2xl bg-brand-violet/15 text-brand-violet"><GraduationCap size={28} strokeWidth={1.5} aria-hidden="true" /></span>
          <div className="flex-1 min-w-0">
            <h2 id="pros-teachers-title" className="text-xl font-extrabold">{t("proLanding.teachersTitle")}</h2>
            <p className="mt-1 text-sm text-muted-foreground">{t("proLanding.teachersText")}</p>
          </div>
          <Link to="/pro/join/teacher" className={`${ui.btnOutline} shrink-0`} data-testid="pros-teachers-cta">{t("proLanding.teachersCta")}</Link>
        </section>
      </div>

      {/* Plans */}
      <Section id="pros-plans-title" eyebrow={t("proLanding.plansEyebrow")} title={t("proLanding.plansTitle")} subtitle={t("proLanding.plansSubtitle")}>
        <Plans />
      </Section>

      <ProFaq />

      {/* Final call to action */}
      <div className={`${ui.container} pb-16`}>
        <section className="gf-card gf-gradient-border p-8 sm:p-12 text-center" style={{ backgroundImage: "radial-gradient(120% 140% at 50% 0%, color-mix(in srgb, var(--brand-violet) 18%, transparent), transparent 60%)" }} aria-labelledby="pros-final-title" data-testid="pros-final">
          <h2 id="pros-final-title" className="text-2xl sm:text-3xl font-extrabold">{t("proLanding.finalTitle")}</h2>
          <p className="mx-auto mt-3 max-w-xl text-sm sm:text-base text-muted-foreground">{t("proLanding.finalText")}</p>
          <div className="mt-6"><Ctas testId="pros-final" /></div>
        </section>
      </div>
    </div>
  );
}
