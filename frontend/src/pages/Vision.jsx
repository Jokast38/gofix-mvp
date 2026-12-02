// GOFIX VISION on the website: V01 home + V12 history, V02-V06 new analysis, V07-V11 result -> AI MATCH.
// Same API and rules as the app: private photo (sent with the user's token, never a public URL), safety first,
// never a certain diagnosis, and a GoFix expert when the analysis is not enough.
import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Camera, CheckCircle2, Clock, ImageOff, ImagePlus, Info, Loader2, Lock, Phone, ShieldAlert, ShieldCheck, Sparkles, TriangleAlert, UserCheck } from "lucide-react";
import { toast } from "sonner";
import { PageHeader } from "@/components/common/PageSkeleton";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/AuthProvider";
import { useConfig, useWilayas } from "@/hooks/usePublic";
import { useI18n, useLocalized } from "@/i18n";
import { errorCode, formatDate } from "@/lib/format";
import { ui } from "@/lib/ui";
import { marketplaceService, visionService } from "@/services/marketplaceService";
import { startMatch } from "@/pages/Match";

const MAX_SIDE = 1600;
const MAX_BYTES = 8 * 1024 * 1024;

/** Re-encodes the picture in the browser (smaller upload, EXIF/GPS dropped). The server strips metadata anyway. */
async function compress(file) {
  try {
    const bmp = await createImageBitmap(file);
    const scale = Math.min(1, MAX_SIDE / Math.max(bmp.width, bmp.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bmp.width * scale);
    canvas.height = Math.round(bmp.height * scale);
    canvas.getContext("2d").drawImage(bmp, 0, 0, canvas.width, canvas.height);
    const blob = await new Promise((res) => canvas.toBlob(res, "image/jpeg", 0.82));
    if (blob) return new File([blob], "photo.jpg", { type: "image/jpeg" });
  } catch { /* format the browser cannot draw (e.g. HEIC outside Safari): sent as it is, the server converts it */ }
  return file;
}

/** Entry card (home, search). */
export function VisionCta({ className = "" }) {
  const { t } = useI18n();
  const { flag } = useConfig();
  if (!flag("vision")) return null;
  return (
    <div className={`gf-card p-4 sm:p-5 flex flex-col sm:flex-row sm:items-center gap-3 ${className}`} data-testid="vision-cta">
      <span className="grid place-items-center h-11 w-11 shrink-0 rounded-xl bg-brand-pink/15 text-brand-pink"><Camera size={22} aria-hidden="true" /></span>
      <div className="min-w-0 flex-1">
        <p className="font-extrabold">{t("vision.entry")}</p>
        <p className="text-sm text-muted-foreground">{t("vision.entryText")}</p>
      </div>
      <Link to="/vision" className={`${ui.btnGradient} shrink-0`} data-testid="vision-cta-start">{t("vision.start")}</Link>
    </div>
  );
}

export function VisionPhoto({ caseId, size = "thumb", className = "h-48 w-full" }) {
  const [url, setUrl] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!caseId) return undefined;
    let alive = true;
    let objectUrl = null;
    visionService.photo(caseId, size).then((blob) => {
      objectUrl = URL.createObjectURL(blob);
      if (alive) setUrl(objectUrl);
    }).catch(() => alive && setFailed(true));
    return () => { alive = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
  }, [caseId, size]);
  if (failed || !caseId) return <div className={`${className} grid place-items-center rounded-xl bg-secondary`}><ImageOff className="h-6 w-6 text-muted-foreground" aria-hidden="true" /></div>;
  if (!url) return <Skeleton className={`${className} rounded-xl`} />;
  return <img src={url} alt="" className={`${className} rounded-xl object-contain bg-black/80`} data-testid="vision-photo" />;
}

function Pill({ children, tone = "electric" }) {
  const cls = { electric: "bg-brand-electric/15 text-brand-electric border-brand-electric/40", pink: "bg-brand-pink/15 text-brand-pink border-brand-pink/40",
    orange: "bg-brand-orange/15 text-brand-orange border-brand-orange/50", red: "bg-red-500/15 text-red-500 border-red-500/50" }[tone];
  return <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-bold ${cls}`}>{children}</span>;
}

function Chip({ selected, onClick, children, testId }) {
  return (
    <button type="button" onClick={onClick} aria-pressed={selected} data-testid={testId}
      className={`min-h-[44px] rounded-full border px-4 text-sm font-semibold transition-colors ${selected ? "border-brand-pink bg-brand-pink/15 text-brand-pink" : "border-border hover:bg-secondary"}`}>
      {children}
    </button>
  );
}

/** Safety first: gas, fire, live wires, structural risk -> emergency message, no repair advice. */
function VisionSafety({ level, message }) {
  const { t } = useI18n();
  if (!message || !["urgent", "caution"].includes(level)) return null;
  const urgent = level === "urgent";
  return (
    <div role="alert" className={`rounded-2xl border-2 p-4 space-y-2 ${urgent ? "border-red-500 bg-red-500/10" : "border-brand-orange bg-brand-orange/10"}`} data-testid={`vision-safety-${level}`}>
      <p className={`flex items-center gap-2 font-extrabold ${urgent ? "text-red-500" : "text-brand-orange"}`}><ShieldAlert size={22} aria-hidden="true" />{t(`vision.safetyTitle.${level}`)}</p>
      <p className="text-sm" dir="auto">{message}</p>
      {urgent && <a href="tel:14" className={`${ui.btnDanger} w-full sm:w-auto`} data-testid="vision-call14"><Phone size={16} aria-hidden="true" />{t("vision.call14")}</a>}
    </div>
  );
}

function useTrades() {
  const loc = useLocalized();
  const { data = [] } = useQuery({ queryKey: ["cats-all"], queryFn: () => marketplaceService.categories(), staleTime: 300_000 });
  const cats = useMemo(() => data.items || data, [data]);
  const name = (key) => { const c = cats.find((x) => x.key === key); return c ? loc(c) : key; };
  return { cats, name };
}

function LoginNeeded({ from }) {
  const { t } = useI18n();
  return (
    <div className="gf-card p-5 space-y-3">
      <p className="text-sm">{t("vision.loginRequired")}</p>
      <Link to="/login" state={{ from }} className={ui.btnGradient}>{t("nav.login")}</Link>
    </div>
  );
}

function Disabled() {
  const { t } = useI18n();
  return <div className={`${ui.container} py-10`}><p className="gf-card p-6 text-sm">{t("errors.feature_disabled")}</p></div>;
}

/** V01 + V12 */
export default function VisionHome() {
  const { t } = useI18n();
  const { user } = useAuth();
  const { flag } = useConfig();
  const how = t("vision.how");
  if (!flag("vision")) return <Disabled />;
  return (
    <div className={`${ui.container} max-w-3xl py-6 sm:py-10 space-y-6`} data-testid="vision-home">
      <PageHeader eyebrow="GOFIX VISION™" title={t("vision.entry")} subtitle={t("vision.entryText")} />
      <section className="gf-card p-5 space-y-3">
        <ol className="space-y-2">
          {(Array.isArray(how) ? how : []).map((s, i) => (
            <li key={s} className="flex items-start gap-3 text-sm">
              <span className="grid place-items-center h-6 w-6 shrink-0 rounded-full bg-brand-pink text-xs font-extrabold text-white">{i + 1}</span><span>{s}</span>
            </li>
          ))}
        </ol>
        <p className="flex items-start gap-2 text-xs text-muted-foreground"><Info size={14} className="mt-0.5 shrink-0 text-brand-electric" aria-hidden="true" />{t("vision.v1Note")}</p>
        {user ? <Link to="/vision/new" className={`${ui.btnGradient} w-full sm:w-auto`} data-testid="vision-start"><Camera size={18} aria-hidden="true" />{t("vision.start")}</Link>
          : <LoginNeeded from="/vision" />}
      </section>
      {user && (
        <section>
          <h2 className="mb-3 text-lg font-extrabold">{t("vision.history")}</h2>
          <VisionHistory />
        </section>
      )}
    </div>
  );
}

function VisionHistory() {
  const { t } = useI18n();
  const { name } = useTrades();
  const { data, isLoading } = useQuery({ queryKey: ["vision-history"], queryFn: visionService.history, staleTime: 30_000 });
  if (isLoading) return <Skeleton className="h-24 w-full rounded-2xl" />;
  const items = data?.items || [];
  if (!items.length) return <p className="text-sm text-muted-foreground">{t("vision.historyEmpty")}</p>;
  return (
    <ul className="grid gap-3" data-testid="vision-history">
      {items.map((v) => (
        <li key={v.id}>
          <Link to={`/vision/${v.id}`} className="gf-card p-3 flex items-center gap-3 hover:bg-secondary/40" data-testid={`vision-item-${v.id}`}>
            <VisionPhoto caseId={v.id} className="h-16 w-16 shrink-0" />
            <span className="min-w-0 flex-1 space-y-1">
              <span className="block truncate font-bold" dir="auto">{v.category_key ? name(v.category_key) : (v.description || t("vision.title"))}</span>
              <span className="flex flex-wrap gap-1.5">
                <Pill tone={v.status === "quoted" ? "electric" : "orange"}>{t(`vision.status.${v.status}`)}</Pill>
                {["urgent", "caution"].includes(v.safety_level) && <Pill tone={v.safety_level === "urgent" ? "red" : "orange"}>{t(`vision.safetyTitle.${v.safety_level}`)}</Pill>}
              </span>
              <span className="block text-xs text-muted-foreground">{formatDate(v.created_at)}</span>
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

/** V02 consent -> V03 photo -> V04 check -> V05 description -> V06 analysis */
export function VisionNew() {
  const { t, te, lang } = useI18n();
  const { user } = useAuth();
  const { flag } = useConfig();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const [step, setStep] = useState("consent");
  const [consent, setConsent] = useState(false);
  const [dataset, setDataset] = useState(false);
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [description, setDescription] = useState("");
  const [error, setError] = useState(null);
  const cameraRef = useRef(null);
  const galleryRef = useRef(null);

  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview); }, [preview]);

  if (!flag("vision")) return <Disabled />;

  const onPick = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    setError(null);
    const small = await compress(f);
    if (small.size > MAX_BYTES) { setError(te("file_too_large")); return; }
    setFile(small);
    setPreview(URL.createObjectURL(small));
    setStep("describe");
  };

  const analyse = async () => {
    setError(null);
    setStep("sending");
    let created;
    try {
      created = await visionService.create(file, { description: description.trim(), consent_photo: "true", consent_dataset: dataset ? "true" : "false", lang: lang || "fr" });
      setStep("analysing");
      await visionService.analyze(created.id);
      let c = await visionService.get(created.id);
      for (let i = 0; i < 20 && ["uploaded", "processing"].includes(c.status); i += 1) {
        await new Promise((r) => setTimeout(r, 1500));
        c = await visionService.get(created.id);
      }
      qc.setQueryData(["vision-case", created.id], c);
      qc.invalidateQueries({ queryKey: ["vision-history"] });
      navigate(`/vision/${created.id}`, { replace: true });
    } catch (err) {
      if (created) { qc.invalidateQueries({ queryKey: ["vision-history"] }); navigate(`/vision/${created.id}`, { replace: true }); return; }
      const code = errorCode(err);
      setError(code === "network" ? t("vision.offline") : te(code));
      setStep("describe");
    }
  };

  return (
    <div className={`${ui.container} max-w-2xl py-6 sm:py-10`} data-testid="vision-new">
      <PageHeader eyebrow="GOFIX VISION™" title={t("vision.entry")} />
      {!user ? <LoginNeeded from="/vision/new" /> : (
        <>
          {step === "consent" && (
            <section className="gf-card p-5 space-y-3" data-testid="vision-consent">
              <h2 className="flex items-center gap-2 text-lg font-extrabold"><ShieldCheck size={22} className="text-brand-electric" aria-hidden="true" />{t("vision.consentTitle")}</h2>
              {["consent1", "consent2", "consent3"].map((k) => (
                <p key={k} className="flex items-start gap-2 text-sm"><Lock size={14} className="mt-1 shrink-0 text-brand-electric" aria-hidden="true" />{t(`vision.${k}`)}</p>
              ))}
              <p className="text-xs text-muted-foreground">{t("vision.avoidPeople")}</p>
              <label className="flex items-start gap-3 text-sm min-h-[44px]">
                <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} className="mt-0.5 h-5 w-5 shrink-0" data-testid="vision-consent-photo" />{t("vision.consentPhoto")}
              </label>
              <label className="flex items-start gap-3 text-sm min-h-[44px]">
                <input type="checkbox" checked={dataset} onChange={(e) => setDataset(e.target.checked)} className="mt-0.5 h-5 w-5 shrink-0" data-testid="vision-consent-dataset" />{t("vision.consentDataset")}
              </label>
              <button type="button" disabled={!consent} onClick={() => setStep("photo")} className={`${ui.btnGradient} w-full sm:w-auto`} data-testid="vision-consent-next">{t("vision.continue")}</button>
            </section>
          )}

          {step === "photo" && (
            <section className="gf-card p-5 space-y-3" data-testid="vision-capture">
              <h2 className="text-lg font-extrabold">{t("vision.entry")}</h2>
              {/* capture="environment" opens the back camera on phones; on a computer it is a plain file picker. */}
              <input ref={cameraRef} type="file" accept="image/*" capture="environment" className="hidden" onChange={onPick} data-testid="vision-camera-input" />
              <input ref={galleryRef} type="file" accept="image/jpeg,image/png,image/webp,image/heic,image/heif" className="hidden" onChange={onPick} data-testid="vision-gallery-input" />
              <button type="button" onClick={() => cameraRef.current?.click()} className={`${ui.btnGradient} w-full`} data-testid="vision-camera"><Camera size={18} aria-hidden="true" />{t("vision.camera")}</button>
              <button type="button" onClick={() => galleryRef.current?.click()} className={`${ui.btnOutline} w-full`} data-testid="vision-gallery"><ImagePlus size={18} aria-hidden="true" />{t("vision.gallery")}</button>
              {error && <p className="text-sm text-brand-orange" role="alert">{error}</p>}
              <button type="button" onClick={() => setStep("consent")} className={ui.btnGhost}>{t("aimatch.back")}</button>
            </section>
          )}

          {step === "describe" && preview && (
            <section className="space-y-3" data-testid="vision-describe">
              <h2 className="text-lg font-extrabold">{t("vision.checkTitle")}</h2>
              <img src={preview} alt="" className="h-60 w-full rounded-xl object-contain bg-black/80" />
              <button type="button" onClick={() => setStep("photo")} className={ui.btnOutline} data-testid="vision-retake">{t("vision.retake")}</button>
              <label className="block">
                <span className={ui.label}>{t("vision.describe")}</span>
                <textarea value={description} onChange={(e) => setDescription(e.target.value)} maxLength={500} rows={4} dir="auto"
                  placeholder={t("vision.describeHint")} className={`${ui.input} py-3`} data-testid="vision-description" />
              </label>
              <p className="text-xs text-muted-foreground">{t("vision.describeNote")}</p>
              {error && <p className="text-sm text-brand-orange" role="alert" data-testid="vision-error">{error}</p>}
              <button type="button" onClick={analyse} className={`${ui.btnGradient} w-full sm:w-auto`} data-testid="vision-analyse"><Sparkles size={18} aria-hidden="true" />{t("vision.analyse")}</button>
            </section>
          )}

          {(step === "sending" || step === "analysing") && (
            <section className="gf-card p-8 text-center space-y-2" data-testid="vision-analysing" aria-live="polite">
              <Sparkles size={30} className="mx-auto text-brand-electric" aria-hidden="true" />
              <p className="text-lg font-extrabold">{t(step === "sending" ? "vision.uploading" : "vision.analysing")}</p>
              <p className="text-sm text-muted-foreground">{t("vision.analysingText")}</p>
              <Loader2 className="mx-auto animate-spin" aria-hidden="true" />
            </section>
          )}
        </>
      )}
    </div>
  );
}

/** When the analysis is not enough: ask a GoFix expert, wait for the answer, then show it. */
function VisionExpert({ data, tradeName, onChange }) {
  const { t, te } = useI18n();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const ex = data.expert;
  if (ex?.status === "answered") {
    return (
      <section className="gf-card border-brand-electric p-4 space-y-2" data-testid="vision-expert-answer">
        <p className="flex items-center gap-2 font-extrabold"><UserCheck size={18} className="text-brand-electric" aria-hidden="true" />{t("vision.expertTitle")}</p>
        {ex.category_key && <p className="flex flex-wrap items-center gap-2 text-sm"><span className="text-muted-foreground">{t("vision.expertTrade")}</span><Pill tone="pink">{tradeName(ex.category_key)}</Pill></p>}
        {ex.problems?.length > 0 && (
          <div className="space-y-1">
            <p className="text-sm text-muted-foreground">{t("vision.expertProblems")}</p>
            <p className="flex flex-wrap gap-1.5">{ex.problems.map((p) => <Pill key={p.key}>{p.label}</Pill>)}</p>
          </div>
        )}
        {ex.message && <p className="text-sm whitespace-pre-line" dir="auto" data-testid="vision-expert-message">{ex.message}</p>}
      </section>
    );
  }
  if (ex?.status === "pending") {
    return (
      <section className="gf-card p-4 space-y-1" data-testid="vision-expert-pending">
        <p className="flex items-center gap-2 font-extrabold"><Clock size={18} className="text-brand-orange" aria-hidden="true" />{t("vision.expertPendingTitle")}</p>
        <p className="text-sm text-muted-foreground">{t("vision.expertPendingText")}</p>
      </section>
    );
  }
  if (data.status === "quoted" || (data.conclusive && !data.photo_conflict)) return null;
  const send = async () => {
    setBusy(true);
    try {
      onChange(await visionService.askExpert(data.id, note.trim()));
      toast.success(t("vision.expertSent"));
    } catch (err) { toast.error(te(errorCode(err))); } finally { setBusy(false); }
  };
  return (
    <section className="gf-card p-4 space-y-3" data-testid="vision-expert-ask">
      <p className="flex items-center gap-2 font-extrabold"><UserCheck size={18} className="text-brand-electric" aria-hidden="true" />{t("vision.expertAskTitle")}</p>
      <p className="text-sm text-muted-foreground">{t("vision.expertAskText")}</p>
      {open ? (
        <>
          <label className="block">
            <span className={ui.label}>{t("vision.expertNote")}</span>
            <textarea value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} rows={3} dir="auto" className={`${ui.input} py-3`} data-testid="vision-expert-note" />
          </label>
          <button type="button" onClick={send} disabled={busy} className={ui.btnPrimary} data-testid="vision-expert-send">
            {busy && <Loader2 size={16} className="animate-spin" aria-hidden="true" />}{t("vision.expertSend")}
          </button>
        </>
      ) : <button type="button" onClick={() => setOpen(true)} className={ui.btnOutline} data-testid="vision-expert-open">{t("vision.expertAsk")}</button>}
    </section>
  );
}

/** V07 result + V09 safety + trade + V08 questions + place -> AI MATCH (V10/V11) */
export function VisionCase() {
  const { id } = useParams();
  const { t } = useI18n();
  const { user } = useAuth();
  const { flag } = useConfig();
  const { data, isLoading, isError, refetch } = useQuery({ queryKey: ["vision-case", id], queryFn: () => visionService.get(id), enabled: Boolean(id && user) });
  const retry = async () => { await visionService.analyze(id); refetch(); };
  if (!flag("vision")) return <Disabled />;
  return (
    <div className={`${ui.container} max-w-2xl py-6 sm:py-10`}>
      <p className="mb-3"><Link to="/vision" className="text-sm font-bold text-brand-electric">GOFIX VISION™</Link></p>
      {!user ? <LoginNeeded from={`/vision/${id}`} /> : isLoading ? <Skeleton className="h-96 w-full rounded-2xl" /> : isError || !data ? (
        <div className="gf-card p-5 space-y-3"><p>{t("errors.not_found")}</p><button type="button" onClick={() => refetch()} className={ui.btnOutline}>{t("vision.retry")}</button></div>
      ) : data.status === "failed" || data.status === "uploaded" ? (
        <div className="gf-card p-5 space-y-3" data-testid="vision-failed">
          <p>{t("vision.failed")}</p>
          <button type="button" onClick={retry} className={ui.btnGradient} data-testid="vision-retry">{t("vision.retry")}</button>
        </div>
      ) : <CaseView key={`${data.id}-${data.category_key || ""}`} data={data} />}
    </div>
  );
}

function CaseView({ data }) {
  const { t, te } = useI18n();
  const loc = useLocalized();
  const navigate = useNavigate();
  const qc = useQueryClient();
  const { data: wilayas = [] } = useWilayas();
  const { cats, name: tradeName } = useTrades();
  const trades = useMemo(() => cats.filter((c) => (data.trades || []).includes(c.key)), [cats, data.trades]);
  const [trade, setTrade] = useState(data.category_key || (data.conclusive ? data.suggested_category_key : null));
  const [picking, setPicking] = useState(!data.conclusive && !data.category_key);
  const [answers, setAnswers] = useState(data.answers || {});
  const [wilaya, setWilaya] = useState(data.wilaya_code ? String(data.wilaya_code) : "");
  const [busy, setBusy] = useState(false);
  const expertTrade = data.expert?.status === "answered" ? data.expert.category_key : null;
  const [seenExpertTrade, setSeenExpertTrade] = useState(expertTrade);
  if (expertTrade !== seenExpertTrade) {  // the expert answered while the page was open: adopt their trade
    setSeenExpertTrade(expertTrade);
    if (expertTrade && (!trade || picking)) { setTrade(expertTrade); setPicking(false); }
  }
  const questionsFor = data.category_key || data.suggested_category_key;
  const questions = trade && trade === questionsFor ? data.questions || [] : [];
  const refresh = (next) => qc.setQueryData(["vision-case", data.id], next);

  const chooseTrade = async (key) => {
    setTrade(key);
    setPicking(false);
    if (key === questionsFor) return;
    setAnswers({});
    try { refresh(await visionService.answer(data.id, { category_key: key, answers: {} })); } catch (err) { toast.error(te(errorCode(err))); }
  };
  const seePros = async () => {
    setBusy(true);
    try {
      const res = await visionService.answer(data.id, { category_key: trade, answers, wilaya_code: wilaya ? Number(wilaya) : null, commune: data.commune || null });
      refresh(res);
      qc.invalidateQueries({ queryKey: ["vision-history"] });
      startMatch({ category_key: trade, description: res.request_text || data.description || "", when: res.urgency === "high" ? "today" : "week",
        wilaya_code: wilaya, commune: res.commune || "", vision_case_id: data.id });
      navigate("/match?step=results");
    } catch (err) { toast.error(te(errorCode(err))); setBusy(false); }
  };
  const remove = async () => {
    if (!window.confirm(t("vision.deleteConfirm"))) return;
    try {
      await visionService.remove(data.id);
      qc.invalidateQueries({ queryKey: ["vision-history"] });
      toast.success(t("vision.deleted"));
      navigate("/vision", { replace: true });
    } catch (err) { toast.error(te(errorCode(err))); }
  };
  const unanswered = questions.filter((q) => !answers[q.id]).length;

  return (
    <div className="space-y-4" data-testid="vision-case">
      <VisionPhoto caseId={data.id} size="full" className="h-64 w-full" />
      <VisionSafety level={data.safety_level} message={data.safety_message} />
      {data.quality_notes?.length > 0 && (
        <p className="flex items-start gap-2 text-xs text-brand-orange"><TriangleAlert size={14} className="mt-0.5 shrink-0" aria-hidden="true" />{data.quality_notes.join(" ")}</p>
      )}

      <section className="gf-card p-4 space-y-2" data-testid="vision-result">
        <p className="flex flex-wrap items-center gap-2 font-extrabold"><Sparkles size={18} className="text-brand-electric" aria-hidden="true" />{t("vision.resultTitle")}
          {data.conclusive && data.confidence > 0 && <Pill>{t("vision.confidence", { n: Math.round(data.confidence * 100) })}</Pill>}</p>
        <p className="text-sm" dir="auto" data-testid="vision-summary">{data.summary}</p>
        {data.problems?.length > 0 && (
          <p className="flex flex-wrap items-center gap-1.5" data-testid="vision-problems">
            <span className="text-xs text-muted-foreground">{t("vision.photoSuggests")}</span>
            {data.problems.map((p) => <Pill key={p.key}>{p.label}</Pill>)}
          </p>
        )}
        <p className="text-xs text-muted-foreground">{t("vision.indicative")}</p>
      </section>

      <VisionExpert data={data} tradeName={tradeName} onChange={(next) => { refresh(next); setTrade(next.category_key || trade); }} />

      {data.status === "quoted" ? (
        <section className="gf-card p-5 text-center space-y-2" data-testid="vision-quoted">
          <CheckCircle2 size={36} className="mx-auto text-brand-electric" aria-hidden="true" />
          <p className="font-extrabold">{t("vision.status.quoted")}</p>
          <Link to="/requests" className={ui.btnGradient}>{t("vision.viewRequest")}</Link>
        </section>
      ) : (
        <>
          <section className="space-y-2">
            <p className="font-extrabold">{trade && !picking ? t("vision.likely") : t("vision.chooseTrade")}</p>
            {trade && !picking ? (
              <div className="flex flex-wrap items-center gap-2">
                <Chip selected testId={`vision-trade-${trade}`}>{tradeName(trade)}</Chip>
                <button type="button" onClick={() => setPicking(true)} className="min-h-[44px] text-sm font-bold text-brand-electric" data-testid="vision-change-trade">{t("vision.changeTrade")}</button>
              </div>
            ) : (
              <div className="flex flex-wrap gap-2">
                {trades.map((c) => <Chip key={c.key} selected={trade === c.key} onClick={() => chooseTrade(c.key)} testId={`vision-pick-${c.key}`}>{loc(c)}</Chip>)}
              </div>
            )}
          </section>

          {trade && !picking && questions.length > 0 && (
            <section className="gf-card p-4 space-y-4" data-testid="vision-questions">
              <div><p className="font-extrabold">{t("vision.questionsTitle")}</p><p className="text-xs text-muted-foreground">{t("vision.questionsHint")}</p></div>
              {questions.map((q) => (
                <fieldset key={q.id} className="space-y-2" data-testid={`vision-q-${q.id}`}>
                  <legend className="font-bold text-sm" dir="auto">{q.text}</legend>
                  <div className="flex flex-wrap gap-2">
                    {q.options.map((o) => <Chip key={o.id} selected={answers[q.id] === o.id} onClick={() => setAnswers((a) => ({ ...a, [q.id]: o.id }))} testId={`vision-a-${q.id}-${o.id}`}>{o.label}</Chip>)}
                  </div>
                </fieldset>
              ))}
            </section>
          )}

          {trade && !picking && (
            <label className="block">
              <span className={ui.label}>{t("vision.place")}</span>
              <select value={wilaya} onChange={(e) => setWilaya(e.target.value)} className={`${ui.input} appearance-none`} data-testid="vision-wilaya">
                <option value="">—</option>
                {wilayas.map((w) => <option key={w.code} value={w.code}>{`${String(w.code).padStart(2, "0")} – ${loc(w)}`}</option>)}
              </select>
            </label>
          )}

          <button type="button" onClick={seePros} disabled={busy || !trade || picking || !wilaya || unanswered > 0} className={`${ui.btnGradient} w-full`} data-testid="vision-see-pros">
            {busy && <Loader2 size={16} className="animate-spin" aria-hidden="true" />}{t("vision.seePros")}
          </button>
        </>
      )}
      <div className="flex flex-wrap items-center justify-between gap-2">
        {data.expires_at ? <p className="text-xs text-muted-foreground">{t("vision.expires", { date: formatDate(data.expires_at) })}</p> : <span />}
        <button type="button" onClick={remove} className={ui.btnGhost} data-testid="vision-delete">{t("vision.delete")}</button>
      </div>
    </div>
  );
}
