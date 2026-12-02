// GOFIX VISION building blocks: the private photo (sent with the user's token, never a public URL), the safety
// banner, and the case view (indicative result -> trade -> questions -> AI MATCH) used by /vision/[id].
import { useEffect, useMemo, useState } from "react";
import { Linking, Platform, Pressable, View } from "react-native";
import { Image } from "expo-image";
import { router } from "expo-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Clock, ImageOff, Phone, ShieldAlert, Sparkles, TriangleAlert, UserCheck } from "lucide-react-native";
import { api, errorCode, session } from "@/api/client";
import { catalogService, visionService } from "@/api/services";
import { useWilayas } from "@/hooks/auth";
import { useI18n, useLocalized } from "@/i18n";
import { formatDate } from "@/lib/format";
import { EMPTY_DRAFT, matchDraft } from "@/lib/matchDraft";
import { alpha, BRAND, useTheme } from "@/theme";
import { Btn, Card, Chip, confirm, Field, Input, Pill, Row, SelectField, Txt, useToast } from "@/ui";

/** Private photo of a case. Native: the token goes in the image request headers. Web: fetched as a blob. */
export function VisionPhoto({ caseId, size = "thumb", height = 180, style }) {
  const { c } = useTheme();
  const [webUri, setWebUri] = useState(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (Platform.OS !== "web" || !caseId) return undefined;
    let url = null;
    let alive = true;
    api.get(`/vision/cases/${caseId}/photo`, { params: { size }, responseType: "blob" })
      .then((r) => { url = URL.createObjectURL(r.data); if (alive) setWebUri(url); })
      .catch(() => alive && setFailed(true));
    return () => { alive = false; if (url) URL.revokeObjectURL(url); };
  }, [caseId, size]);
  const box = [{ height, borderRadius: 12, overflow: "hidden", backgroundColor: alpha(c.text, 0.06), alignItems: "center", justifyContent: "center" }, style];
  if (failed || !caseId) return <View style={box}><ImageOff size={28} color={c.muted} /></View>;
  const source = Platform.OS === "web" ? (webUri ? { uri: webUri } : null)
    : { uri: visionService.photoUrl(caseId, size), headers: { Authorization: `Bearer ${session.access}` } };
  return (
    <View style={box}>
      {source ? <Image source={source} style={{ width: "100%", height: "100%" }} contentFit="contain" onError={() => setFailed(true)}
        accessibilityIgnoresInvertColors testID="vision-photo" /> : null}
    </View>
  );
}

/** Safety first (cahier §5): gas, fire, live wires, structural risk -> emergency message, no repair advice. */
export function VisionSafety({ level, message }) {
  const { t } = useI18n();
  if (!message || !["urgent", "caution"].includes(level)) return null;
  const color = level === "urgent" ? "#E5484D" : BRAND.orange;
  return (
    <View style={{ borderWidth: 2, borderColor: color, backgroundColor: alpha(color, 0.12), borderRadius: 14, padding: 14, gap: 8 }}
      accessibilityRole="alert" testID={`vision-safety-${level}`}>
      <Row gap={8}><ShieldAlert size={22} color={color} /><Txt weight={800} color={color}>{t(`vision.safetyTitle.${level}`)}</Txt></Row>
      <Txt variant="small" auto>{message}</Txt>
      {level === "urgent" ? <Btn small icon={Phone} title={t("vision.call14")} onPress={() => Linking.openURL("tel:14")} style={{ backgroundColor: color }} testID="vision-call14" /> : null}
    </View>
  );
}

/** When the analysis is not enough: ask a GoFix expert, wait for the answer, then show it. */
function VisionExpert({ data, tradeName, onChange }) {
  const { t, te } = useI18n();
  const toast = useToast();
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const ex = data.expert;
  if (ex?.status === "answered") {
    return (
      <Card style={{ gap: 8, borderColor: BRAND.electric, borderWidth: 1 }} testID="vision-expert-answer">
        <Row gap={8}><UserCheck size={18} color={BRAND.electric} /><Txt weight={800}>{t("vision.expertTitle")}</Txt></Row>
        {ex.category_key ? <Row gap={8} wrap><Txt variant="small" muted>{t("vision.expertTrade")}</Txt><Pill label={tradeName(ex.category_key)} color={BRAND.pink} /></Row> : null}
        {ex.problems?.length ? (
          <View style={{ gap: 4 }}>
            <Txt variant="small" muted>{t("vision.expertProblems")}</Txt>
            <Row gap={6} wrap>{ex.problems.map((p) => <Pill key={p.key} label={p.label} color={BRAND.electric} />)}</Row>
          </View>
        ) : null}
        {ex.message ? <Txt variant="small" auto testID="vision-expert-message">{ex.message}</Txt> : null}
      </Card>
    );
  }
  if (ex?.status === "pending") {
    return (
      <Card style={{ gap: 6 }} testID="vision-expert-pending">
        <Row gap={8}><Clock size={18} color={BRAND.orange} /><Txt weight={800}>{t("vision.expertPendingTitle")}</Txt></Row>
        <Txt variant="small" muted>{t("vision.expertPendingText")}</Txt>
      </Card>
    );
  }
  if (data.status === "quoted" || (data.conclusive && !data.photo_conflict)) return null;
  const send = async () => {
    setBusy(true);
    try {
      onChange(await visionService.askExpert(data.id, note.trim()));
      toast(t("vision.expertSent"));
    } catch (err) { toast(te(errorCode(err)), "error"); } finally { setBusy(false); }
  };
  return (
    <Card style={{ gap: 10 }} testID="vision-expert-ask">
      <Row gap={8}><UserCheck size={18} color={BRAND.electric} /><Txt weight={800}>{t("vision.expertAskTitle")}</Txt></Row>
      <Txt variant="small" muted>{t("vision.expertAskText")}</Txt>
      {open ? (
        <>
          <Field label={t("vision.expertNote")}>
            <Input multiline value={note} onChangeText={setNote} maxLength={500} testID="vision-expert-note" />
          </Field>
          <Btn title={t("vision.expertSend")} loading={busy} onPress={send} testID="vision-expert-send" />
        </>
      ) : <Btn variant="outline" title={t("vision.expertAsk")} onPress={() => setOpen(true)} testID="vision-expert-open" />}
    </Card>
  );
}

function Question({ q, value, onChange }) {
  return (
    <View style={{ gap: 6 }} testID={`vision-q-${q.id}`}>
      <Txt weight={700} auto>{q.text}</Txt>
      <Row gap={8} wrap>
        {q.options.map((o) => <Chip key={o.id} label={o.label} selected={value === o.id} color={BRAND.pink} onPress={() => onChange(o.id)} testID={`vision-a-${q.id}-${o.id}`} />)}
      </Row>
    </View>
  );
}

/** V07 (indicative result) + V09 (safety) + trade choice + V08 (questions) + place -> AI MATCH (V10/V11). */
export function VisionCaseView({ data }) {
  const { t, te } = useI18n();
  const loc = useLocalized();
  const toast = useToast();
  const qc = useQueryClient();
  const { data: wilayas = [] } = useWilayas();
  const { data: cats = [] } = useQuery({ queryKey: ["cats-all"], queryFn: () => catalogService.categories(), staleTime: 300_000 });
  const trades = useMemo(() => cats.filter((cat) => (data.trades || []).includes(cat.key)), [cats, data.trades]);
  const tradeName = (key) => { const cat = cats.find((x) => x.key === key); return cat ? loc(cat) : key; };
  const [trade, setTrade] = useState(data.category_key || (data.conclusive ? data.suggested_category_key : null));
  const [picking, setPicking] = useState(!data.conclusive && !data.category_key);
  const [answers, setAnswers] = useState(data.answers || {});
  const [wilaya, setWilaya] = useState(data.wilaya_code ? String(data.wilaya_code) : "");
  const [busy, setBusy] = useState(false);
  // The expert's answer can arrive while the screen is open (push -> refetch): adopt their trade if none was chosen.
  const expertTrade = data.expert?.status === "answered" ? data.expert.category_key : null;
  const [seenExpertTrade, setSeenExpertTrade] = useState(expertTrade);
  if (expertTrade !== seenExpertTrade) {  // adjust state during render (react.dev "you might not need an effect")
    setSeenExpertTrade(expertTrade);
    if (expertTrade && (!trade || picking)) { setTrade(expertTrade); setPicking(false); }
  }
  const questionsFor = data.category_key || data.suggested_category_key;
  const questions = trade && trade === questionsFor ? data.questions : [];

  const refresh = (next) => qc.setQueryData(["vision-case", data.id], next);
  const chooseTrade = async (key) => {
    setTrade(key);
    setPicking(false);
    if (key === questionsFor) return;
    setAnswers({});
    try { refresh(await visionService.answer(data.id, { category_key: key, answers: {} })); }  // questions of the new trade
    catch (err) { toast(te(errorCode(err)), "error"); }
  };
  const seePros = async () => {
    setBusy(true);
    try {
      const res = await visionService.answer(data.id, { category_key: trade, answers, wilaya_code: wilaya ? Number(wilaya) : null, commune: data.commune || null });
      refresh(res);
      qc.invalidateQueries({ queryKey: ["vision-history"] });
      matchDraft.set({ ...EMPTY_DRAFT, step: "results", category_key: trade, description: res.request_text || data.description,
        when: res.urgency === "high" ? "today" : "week", wilaya_code: wilaya, commune: res.commune || "", vision_case_id: data.id });
      router.push("/match");
    } catch (err) { toast(te(errorCode(err)), "error"); } finally { setBusy(false); }
  };
  const remove = async () => {
    if (!(await confirm(t("vision.delete"), t("vision.deleteConfirm"), t("vision.delete"), t("common.cancel")))) return;
    try {
      await visionService.remove(data.id);
      qc.invalidateQueries({ queryKey: ["vision-history"] });
      toast(t("vision.deleted"));
      router.replace("/vision");
    } catch (err) { toast(te(errorCode(err)), "error"); }
  };

  const unanswered = questions.filter((q) => !answers[q.id]).length;
  return (
    <View style={{ gap: 14 }} testID="vision-case">
      <VisionPhoto caseId={data.id} size="full" height={220} />
      <VisionSafety level={data.safety_level} message={data.safety_message} />
      {data.quality_notes?.length ? (
        <Row gap={6} style={{ alignItems: "flex-start" }}><TriangleAlert size={14} color={BRAND.orange} />
          <Txt variant="tiny" color={BRAND.orange} style={{ flex: 1 }}>{data.quality_notes.join(" ")}</Txt></Row>
      ) : null}

      <Card style={{ gap: 8 }} testID="vision-result">
        <Row gap={8} wrap><Sparkles size={18} color={BRAND.electric} /><Txt weight={800}>{t("vision.resultTitle")}</Txt>
          {data.conclusive && data.confidence > 0 ? <Pill label={t("vision.confidence", { n: Math.round(data.confidence * 100) })} color={BRAND.electric} /> : null}</Row>
        <Txt variant="small" auto testID="vision-summary">{data.summary}</Txt>
        {data.problems?.length ? (
          <Row gap={6} wrap testID="vision-problems">
            <Txt variant="tiny" muted>{t("vision.photoSuggests")}</Txt>
            {data.problems.map((p) => <Pill key={p.key} label={p.label} color={BRAND.electric} />)}
          </Row>
        ) : null}
        <Txt variant="tiny" muted>{t("vision.indicative")}</Txt>
      </Card>

      <VisionExpert data={data} tradeName={tradeName} onChange={(next) => { refresh(next); setTrade(next.category_key || trade); }} />

      {data.status === "quoted" ? (
        <Card style={{ alignItems: "center", gap: 8 }} testID="vision-quoted">
          <CheckCircle2 size={36} color={BRAND.electric} />
          <Txt weight={800}>{t("vision.status.quoted")}</Txt>
          <Btn small variant="gradient" title={t("vision.viewRequest")} onPress={() => router.push("/requests")} />
        </Card>
      ) : (
        <>
          <View style={{ gap: 8 }}>
            <Txt weight={800}>{trade && !picking ? t("vision.likely") : t("vision.chooseTrade")}</Txt>
            {trade && !picking ? (
              <Row gap={8} wrap>
                <Chip label={tradeName(trade)} selected color={BRAND.pink} testID={`vision-trade-${trade}`} />
                <Pressable onPress={() => setPicking(true)} style={{ minHeight: 44, justifyContent: "center" }} accessibilityRole="button" testID="vision-change-trade">
                  <Txt variant="small" color={BRAND.electric} weight={700}>{t("vision.changeTrade")}</Txt>
                </Pressable>
              </Row>
            ) : (
              <Row gap={8} wrap>
                {trades.map((cat) => <Chip key={cat.key} label={loc(cat)} selected={trade === cat.key} color={BRAND.pink} onPress={() => chooseTrade(cat.key)} testID={`vision-pick-${cat.key}`} />)}
              </Row>
            )}
          </View>

          {trade && !picking && questions.length ? (
            <Card style={{ gap: 12 }} testID="vision-questions">
              <View><Txt weight={800}>{t("vision.questionsTitle")}</Txt><Txt variant="tiny" muted>{t("vision.questionsHint")}</Txt></View>
              {questions.map((q) => <Question key={q.id} q={q} value={answers[q.id]} onChange={(v) => setAnswers((a) => ({ ...a, [q.id]: v }))} />)}
            </Card>
          ) : null}

          {trade && !picking ? (
            <SelectField label={t("vision.place")} value={wilaya} onChange={setWilaya} testID="vision-wilaya"
              options={wilayas.map((w) => ({ value: String(w.code), label: `${String(w.code).padStart(2, "0")} – ${loc(w)}` }))} />
          ) : null}

          <Btn variant="gradient" title={t("vision.seePros")} loading={busy} disabled={!trade || picking || !wilaya || unanswered > 0} onPress={seePros} testID="vision-see-pros" />
        </>
      )}
      <Row style={{ justifyContent: "space-between", alignItems: "center" }} wrap gap={8}>
        {data.expires_at ? <Txt variant="tiny" muted>{t("vision.expires", { date: formatDate(data.expires_at) })}</Txt> : <View />}
        <Btn small variant="ghost" title={t("vision.delete")} onPress={remove} testID="vision-delete" />
      </Row>
    </View>
  );
}

/** V12: the user's analyses. */
export function VisionHistory() {
  const { t } = useI18n();
  const loc = useLocalized();
  const { data } = useQuery({ queryKey: ["vision-history"], queryFn: () => visionService.history(), staleTime: 30_000 });
  const { data: cats = [] } = useQuery({ queryKey: ["cats-all"], queryFn: () => catalogService.categories(), staleTime: 300_000 });
  const items = data?.items || [];
  if (!items.length) return <Txt variant="small" muted>{t("vision.historyEmpty")}</Txt>;
  return (
    <View style={{ gap: 10 }} testID="vision-history">
      {items.map((v) => {
        const cat = cats.find((x) => x.key === v.category_key);
        return (
          <Pressable key={v.id} onPress={() => router.push(`/vision/${v.id}`)} accessibilityRole="button" testID={`vision-item-${v.id}`}>
            <Card style={{ flexDirection: "row", gap: 12, alignItems: "center" }}>
              <VisionPhoto caseId={v.id} height={64} style={{ width: 64 }} />
              <View style={{ flex: 1, gap: 4 }}>
                <Txt weight={700} numberOfLines={1}>{cat ? loc(cat) : (v.description || t("vision.title"))}</Txt>
                <Row gap={6} wrap>
                  <Pill label={t(`vision.status.${v.status}`)} color={v.status === "quoted" ? BRAND.electric : BRAND.orange} />
                  {["urgent", "caution"].includes(v.safety_level) ? <Pill label={t(`vision.safetyTitle.${v.safety_level}`)} color={v.safety_level === "urgent" ? "#E5484D" : BRAND.orange} /> : null}
                </Row>
                <Txt variant="tiny" muted>{formatDate(v.created_at)}</Txt>
              </View>
            </Card>
          </Pressable>
        );
      })}
    </View>
  );
}
