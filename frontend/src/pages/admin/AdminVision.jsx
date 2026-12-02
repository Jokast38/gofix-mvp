import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { AlertTriangle, Camera, CheckCircle2, ImageOff } from "lucide-react";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { useAuth } from "@/hooks/AuthProvider";
import { useI18n } from "@/i18n";
import { api } from "@/lib/api";
import { errorCode, formatDateTime } from "@/lib/format";
import { ui } from "@/lib/ui";
import { marketplaceService } from "@/services/marketplaceService";

const get = async (url, params) => (await api.get(url, { params })).data;
const visionAdmin = {
  reviews: (status, page) => get("/admin/vision/reviews", { status, page }),
  answer: async (id, body) => (await api.post(`/admin/vision/reviews/${id}`, body)).data,
  photo: async (id, size) => (await api.get(`/vision/cases/${id}/photo`, { params: { size }, responseType: "blob" })).data,
  models: () => get("/admin/vision/models"),
  activate: (version) => api.post(`/admin/vision/models/${encodeURIComponent(version)}/activate`),
  deactivate: () => api.post("/admin/vision/models/deactivate"),
  stats: () => get("/admin/vision/stats"),
};
const pct = (v) => (v === null || v === undefined || Number.isNaN(v) ? "—" : `${Math.round(v * 100)} %`);

function PrivatePhoto({ id, size = "thumb", className }) {
  const [url, setUrl] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let alive = true;
    let objectUrl = null;
    visionAdmin.photo(id, size).then((blob) => {
      objectUrl = URL.createObjectURL(blob);
      if (alive) setUrl(objectUrl);
    }).catch(() => alive && setFailed(true));
    return () => { alive = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [id, size]);
  if (failed) return <div className={`${className} grid place-items-center bg-secondary`}><ImageOff className="h-6 w-6 text-muted-foreground" aria-hidden /></div>;
  if (!url) return <Skeleton className={className} />;
  return <img src={url} alt="" className={`${className} object-contain bg-black/80`} />;
}

function useTradeNames() {
  const { lang } = useI18n();
  const { data = [] } = useQuery({ queryKey: ["cats-all"], queryFn: () => marketplaceService.categories(), staleTime: 300_000 });
  return useMemo(() => Object.fromEntries((data.items || data).map((c) => [c.key, c[`name_${lang}`] || c.name_fr || c.key])), [data, lang]);
}

function ReviewForm({ item, problems, trades, onDone }) {
  const { t, te, lang } = useI18n();
  const names = useTradeNames();
  const prev = item.answer || {};
  const [trade, setTrade] = useState(prev.trade || item.final_category_key || item.machine.category_key || "");
  const [picked, setPicked] = useState(prev.problems || []);
  const [level, setLevel] = useState(prev.safety_level || "normal");
  const [message, setMessage] = useState(prev.message || "");
  const [usable, setUsable] = useState(prev.photo_usable ?? true);
  const [busy, setBusy] = useState(false);
  const byTrade = useMemo(() => {
    const groups = {};
    problems.forEach((p) => { (groups[p.trade || "none"] ||= []).push(p); });
    return groups;
  }, [problems]);
  const toggle = (key) => setPicked((cur) => (cur.includes(key) ? cur.filter((k) => k !== key) : cur.length < 6 ? [...cur, key] : cur));
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      await visionAdmin.answer(item.id, { trade, problems: picked, safety_level: level, message: message.trim(), photo_usable: usable });
      toast.success(t("adminVision.sent"));
      onDone();
    } catch (err) {
      toast.error(te(errorCode(err)));
    } finally {
      setBusy(false);
    }
  };
  return (
    <form onSubmit={submit} className="space-y-5" data-testid="vision-review-form">
      <label className="block">
        <span className="text-sm font-bold">{t("adminVision.trade")}</span>
        <select required value={trade} onChange={(e) => setTrade(e.target.value)} className={`${ui.input} mt-1 min-h-[44px]`} data-testid="vision-review-trade">
          <option value="">{t("adminVision.chooseTrade")}</option>
          {trades.map((k) => <option key={k} value={k}>{names[k] || k}</option>)}
        </select>
      </label>
      <fieldset>
        <legend className="text-sm font-bold">{t("adminVision.problems")}</legend>
        <p className="text-xs text-muted-foreground">{t("adminVision.problemsHint")}</p>
        <div className="mt-2 space-y-3">
          {Object.entries(byTrade).map(([tr, list]) => (
            <div key={tr}>
              <p className="text-xs font-bold text-muted-foreground">{tr === "none" ? t("adminVision.other") : names[tr] || tr}</p>
              <div className="mt-1 flex flex-wrap gap-2">
                {list.map((p) => {
                  const on = picked.includes(p.key);
                  return (
                    <button key={p.key} type="button" aria-pressed={on} onClick={() => toggle(p.key)} data-testid={`vision-review-problem-${p.key}`}
                      className={`rounded-full border px-3 min-h-[36px] text-sm ${on ? "border-brand-electric bg-brand-electric/15 font-bold" : "border-border"}`}>
                      {p[lang] || p.fr}{p.safety && <AlertTriangle className="inline h-3.5 w-3.5 ms-1 text-brand-orange" aria-label={t("adminVision.safetyProblem")} />}
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend className="text-sm font-bold">{t("adminVision.safety")}</legend>
        <div className="mt-2 flex flex-wrap gap-2">
          {["normal", "caution", "urgent"].map((l) => (
            <button key={l} type="button" aria-pressed={level === l} onClick={() => setLevel(l)} data-testid={`vision-review-level-${l}`}
              className={`rounded-full border px-4 min-h-[40px] text-sm font-bold ${level === l ? (l === "urgent" ? "border-red-500 bg-red-500/15" : "border-brand-electric bg-brand-electric/15") : "border-border"}`}>
              {t(`adminVision.level.${l}`)}
            </button>
          ))}
        </div>
      </fieldset>
      <label className="block">
        <span className="text-sm font-bold">{t("adminVision.message")}</span>
        <span className="block text-xs text-muted-foreground">{t("adminVision.messageHint", { lang: t(`adminVision.langs.${item.lang}`) })}</span>
        <textarea required minLength={3} maxLength={1000} rows={4} value={message} onChange={(e) => setMessage(e.target.value)}
          dir={item.lang === "ar" ? "rtl" : "auto"} className={`${ui.input} mt-1`} data-testid="vision-review-message" />
      </label>
      <label className="flex items-start justify-between gap-4">
        <span>
          <span className="block text-sm font-bold">{t("adminVision.usable")}</span>
          <span className="block text-xs text-muted-foreground">{item.consent_dataset ? t("adminVision.usableHint") : t("adminVision.noConsent")}</span>
        </span>
        <Switch checked={usable} onCheckedChange={setUsable} aria-label={t("adminVision.usable")} data-testid="vision-review-usable" />
      </label>
      <button type="submit" disabled={busy || !trade || message.trim().length < 3} className={`${ui.btnPrimary} w-full sm:w-auto`} data-testid="vision-review-submit">
        {item.answer ? t("adminVision.update") : t("adminVision.send")}
      </button>
    </form>
  );
}

function ReviewDetail({ item, problems, trades, onClose }) {
  const { t, lang } = useI18n();
  const names = useTradeNames();
  const label = (key) => (problems.find((p) => p.key === key) || {})[lang] || key;
  return (
    <div className="gf-card p-4 sm:p-6 space-y-5" data-testid="vision-review-detail">
      <div className="flex items-center justify-between gap-3">
        <h3 className="font-bold">{t("adminVision.case")} · {formatDateTime(item.requested_at, lang)}</h3>
        <button type="button" onClick={onClose} className={ui.btnGhost}>{t("adminVision.back")}</button>
      </div>
      <div className="grid gap-5 lg:grid-cols-2">
        <div className="space-y-3">
          <PrivatePhoto id={item.id} size="full" className="w-full max-h-[480px] rounded-xl" />
          {Object.entries(item.quality).filter(([, bad]) => bad).length > 0 && (
            <p className="text-xs text-brand-orange">{Object.entries(item.quality).filter(([, bad]) => bad).map(([k]) => t(`adminVision.quality.${k}`)).join(" · ")}</p>
          )}
          <dl className="text-sm space-y-2">
            <div><dt className="font-bold">{t("adminVision.description")}</dt><dd dir="auto" className="whitespace-pre-wrap">{item.description || "—"}</dd></div>
            {item.user_note && <div><dt className="font-bold">{t("adminVision.note")}</dt><dd dir="auto">{item.user_note}</dd></div>}
            {Object.keys(item.answers).length > 0 && (
              <div><dt className="font-bold">{t("adminVision.answers")}</dt><dd className="text-xs" dir="ltr">{Object.entries(item.answers).map(([k, v]) => `${k}: ${v}`).join(" · ")}</dd></div>
            )}
            <div>
              <dt className="font-bold">{t("adminVision.machine")}</dt>
              <dd className="text-xs">
                {item.machine.category_key ? `${names[item.machine.category_key] || item.machine.category_key} (${pct(item.machine.confidence)})` : t("adminVision.machineNone")}
                {item.machine.problems.length > 0 && ` · ${item.machine.problems.map((p) => `${label(p.problem)} ${pct(p.score)}`).join(", ")}`}
                {item.machine.engine && <span className="block text-muted-foreground" dir="ltr">{item.machine.engine}</span>}
              </dd>
            </div>
          </dl>
        </div>
        <ReviewForm key={item.id} item={item} problems={problems} trades={trades} onDone={onClose} />
      </div>
    </div>
  );
}

function Reviews() {
  const { t, lang } = useI18n();
  const qc = useQueryClient();
  const [status, setStatus] = useState("pending");
  const [open, setOpen] = useState(null);
  const { data, isLoading } = useQuery({ queryKey: ["admin-vision-reviews", status], queryFn: () => visionAdmin.reviews(status, 1) });
  const names = useTradeNames();
  if (isLoading) return <Skeleton className="h-48 rounded-xl" />;
  const items = data?.items || [];
  const current = open && items.find((i) => i.id === open);
  if (current) {
    return <ReviewDetail item={current} problems={data.problems} trades={data.trades}
      onClose={() => { setOpen(null); qc.invalidateQueries({ queryKey: ["admin-vision-reviews"] }); }} />;
  }
  return (
    <div>
      <div className="flex flex-wrap gap-2 mb-4">
        {["pending", "answered"].map((s) => (
          <button key={s} type="button" aria-pressed={status === s} onClick={() => setStatus(s)} data-testid={`vision-reviews-${s}`}
            className={`rounded-full border px-4 min-h-[40px] text-sm font-bold ${status === s ? "border-brand-electric bg-brand-electric/15" : "border-border"}`}>
            {t(`adminVision.status.${s}`)}{s === "pending" && data ? ` (${data.pending})` : ""}
          </button>
        ))}
      </div>
      {items.length === 0 ? <p className="text-sm text-muted-foreground">{t(`adminVision.empty.${status}`)}</p> : (
        <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
          {items.map((i) => (
            <li key={i.id}>
              <button type="button" onClick={() => setOpen(i.id)} className="gf-card w-full p-3 text-start flex gap-3 hover:border-brand-electric" data-testid={`vision-review-${i.id}`}>
                <PrivatePhoto id={i.id} className="h-20 w-20 shrink-0 rounded-lg" />
                <span className="min-w-0">
                  <span className="block text-xs text-muted-foreground">{formatDateTime(i.requested_at, lang)}</span>
                  <span className="block text-sm line-clamp-2" dir="auto">{i.description || t("adminVision.noDescription")}</span>
                  <span className="block text-xs mt-1">
                    {i.answer ? <><CheckCircle2 className="inline h-3.5 w-3.5 me-1 text-brand-electric" aria-hidden />{names[i.answer.trade] || i.answer.trade}</>
                      : `${t("adminVision.machine")} : ${i.machine.category_key ? names[i.machine.category_key] || i.machine.category_key : t("adminVision.machineNone")}`}
                  </span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Models() {
  const { t, te, lang } = useI18n();
  const { user } = useAuth();
  const qc = useQueryClient();
  const canDecide = ["super_admin", "moderator"].includes(user.admin_role);
  const { data, isLoading } = useQuery({ queryKey: ["admin-vision-models"], queryFn: visionAdmin.models });
  const [show, setShow] = useState(null);
  const act = async (fn, confirmText) => {
    if (confirmText && !window.confirm(confirmText)) return;
    try {
      await fn();
      qc.invalidateQueries({ queryKey: ["admin-vision-models"] });
      toast.success(t("admin.saved"));
    } catch (err) {
      toast.error(te(errorCode(err)));
    }
  };
  if (isLoading) return <Skeleton className="h-48 rounded-xl" />;
  const items = data?.items || [];
  const active = items.find((m) => m.status === "active");
  return (
    <div className="space-y-4">
      <div className="gf-card p-4 text-sm space-y-1">
        <p className="font-bold">{active ? t("adminVision.activeModel", { v: active.version }) : t("adminVision.textOnly")}</p>
        {!data?.service_configured && <p className="text-brand-orange">{t("adminVision.serviceOff")}</p>}
        <p className="text-muted-foreground">{t("adminVision.modelsHint")}</p>
        {active && canDecide && (
          <button type="button" className={`${ui.btnGhost} mt-2`} data-testid="vision-model-deactivate"
            onClick={() => act(visionAdmin.deactivate, t("adminVision.deactivateConfirm"))}>{t("adminVision.deactivate")}</button>
        )}
      </div>
      {items.length === 0 && <p className="text-sm text-muted-foreground">{t("adminVision.noModels")}</p>}
      <ul className="space-y-3">
        {items.map((m) => {
          const r = m.report || {};
          return (
            <li key={m.version} className="gf-card p-4 space-y-3" data-testid={`vision-model-${m.version}`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="font-mono font-bold" dir="ltr">{m.version}</p>
                  <p className="text-xs text-muted-foreground">{formatDateTime(m.created_at, lang)} · {t(`adminVision.modelStatus.${m.status}`)}</p>
                </div>
                {canDecide && m.status !== "active" && (
                  <button type="button" className={ui.btnPrimary} data-testid={`vision-model-activate-${m.version}`}
                    onClick={() => act(() => visionAdmin.activate(m.version), t("adminVision.activateConfirm", { v: m.version }))}>{t("adminVision.activate")}</button>
                )}
              </div>
              <dl className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-sm">
                <div><dt className="text-xs text-muted-foreground">{t("adminVision.score")}</dt><dd className="font-bold">{pct(r.winner?.score)}</dd></div>
                <div><dt className="text-xs text-muted-foreground">{t("adminVision.evaluatedOn")}</dt><dd>{r.evaluated_on || "—"}</dd></div>
                <div><dt className="text-xs text-muted-foreground">{t("adminVision.previous")}</dt><dd>{r.active ? `${r.active.version} · ${pct(r.active.score)}` : "—"}</dd></div>
                <div><dt className="text-xs text-muted-foreground">{t("adminVision.gofixPhotos")}</dt><dd>{r.data?.gofix_train ?? 0} / {r.gofix_holdout?.n ?? 0}</dd></div>
              </dl>
              <button type="button" className={ui.btnGhost} aria-expanded={show === m.version} onClick={() => setShow(show === m.version ? null : m.version)}>
                {show === m.version ? t("adminVision.hideDetails") : t("adminVision.showDetails")}
              </button>
              {show === m.version && (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead><tr className="text-start text-xs text-muted-foreground">
                      <th className="text-start py-1">{t("adminVision.problem")}</th><th>{t("adminVision.precision")}</th><th>{t("adminVision.recall")}</th><th>{t("adminVision.enabled")}</th>
                    </tr></thead>
                    <tbody>
                      {Object.entries(m.per_label).map(([k, v]) => (
                        <tr key={k} className="border-t border-border">
                          <td className="py-1" dir="ltr">{k}</td><td className="text-center">{pct(v.precision)}</td><td className="text-center">{pct(v.recall)}</td>
                          <td className="text-center">{v.enabled ? t("adminVision.yes") : t("adminVision.no")}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  <pre className="mt-3 whitespace-pre-wrap text-xs bg-secondary rounded-lg p-3" dir="auto">{m.metrics_md}</pre>
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function Follow() {
  const { t } = useI18n();
  const names = useTradeNames();
  const { data, isLoading } = useQuery({ queryKey: ["admin-vision-stats"], queryFn: visionAdmin.stats });
  if (isLoading || !data) return <Skeleton className="h-40 rounded-xl" />;
  const cards = [
    ["cases", data.events?.created ?? 0], ["conclusive", data.conclusive_pct === null ? "—" : `${data.conclusive_pct} %`],
    ["expertAsked", data.expert?.requested ?? 0], ["expertPending", data.expert?.pending ?? 0],
    ["machineRight", data.expert?.machine_right_pct === null ? "—" : `${data.expert?.machine_right_pct} %`],
    ["dataset", data.dataset_total ?? 0], ["datasetExpert", data.dataset_expert ?? 0], ["urgent", data.urgent_safety ?? 0],
  ];
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {cards.map(([k, v]) => (
          <div key={k} className="gf-card p-4" data-testid={`vision-stat-${k}`}>
            <p className="text-xs text-muted-foreground">{t(`adminVision.stats.${k}`)}</p>
            <p className="mt-1 text-2xl font-extrabold">{v}</p>
          </div>
        ))}
      </div>
      <p className="text-xs text-muted-foreground">{t("adminVision.stats.hint", { days: data.days })}</p>
      {Object.keys(data.dataset || {}).length > 0 && (
        <div className="gf-card p-4 text-sm">
          <p className="font-bold mb-2">{t("adminVision.stats.byTrade")}</p>
          <ul className="grid sm:grid-cols-2 gap-1">
            {Object.entries(data.dataset).map(([k, n]) => <li key={k} className="flex justify-between gap-2"><span>{names[k] || k}</span><span className="font-bold">{n}</span></li>)}
          </ul>
        </div>
      )}
    </div>
  );
}

export function AdminVision() {
  const { t } = useI18n();
  const [view, setView] = useState("reviews");
  return (
    <div>
      <div className="flex items-center gap-2 mb-1"><Camera className="h-5 w-5 text-brand-electric" aria-hidden /><h2 className="font-bold">{t("adminVision.title")}</h2></div>
      <p className="text-sm text-muted-foreground mb-4">{t("adminVision.intro")}</p>
      <div className="flex flex-wrap gap-2 mb-5" role="tablist">
        {["reviews", "models", "follow"].map((v) => (
          <button key={v} type="button" role="tab" aria-selected={view === v} onClick={() => setView(v)} data-testid={`vision-admin-${v}`}
            className={`rounded-xl px-4 min-h-[40px] text-sm font-bold ${view === v ? "bg-primary text-primary-foreground" : "bg-secondary"}`}>{t(`adminVision.views.${v}`)}</button>
        ))}
      </div>
      {view === "reviews" && <Reviews />}
      {view === "models" && <Models />}
      {view === "follow" && <Follow />}
    </div>
  );
}
