// New VISION case: V02 consent & permissions -> V03 capture / import -> V04 photo check -> V05 description ->
// V06 upload + analysis -> the case screen (V07-V11). The photo is compressed on the phone, EXIF is not requested
// (and the server strips metadata anyway).
import { useState } from "react";
import { Linking, View } from "react-native";
import { Image } from "expo-image";
import * as ImagePicker from "expo-image-picker";
import { router } from "expo-router";
import { useQueryClient } from "@tanstack/react-query";
import { Camera, ImagePlus, Lock, ShieldCheck, Sparkles } from "lucide-react-native";
import { errorCode } from "@/api/client";
import { visionService } from "@/api/services";
import { useAuth } from "@/hooks/auth";
import { useI18n } from "@/i18n";
import { CheckRow } from "@/ui/CheckRow";
import { BRAND } from "@/theme";
import { Btn, Card, Input, Loading, Row, Screen, TopBar, Txt } from "@/ui";

const PICK = { mediaTypes: ["images"], quality: 0.7, exif: false, allowsEditing: false };

export default function NewVisionCase() {
  const { t, te, lang } = useI18n();
  const { user } = useAuth();
  const qc = useQueryClient();
  const [step, setStep] = useState("consent");
  const [consent, setConsent] = useState(false);
  const [dataset, setDataset] = useState(false);
  const [asset, setAsset] = useState(null);
  const [description, setDescription] = useState("");
  const [denied, setDenied] = useState(null);
  const [error, setError] = useState(null);

  const pick = async (source) => {
    setDenied(null);
    const perm = source === "camera" ? await ImagePicker.requestCameraPermissionsAsync() : await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!perm.granted) return setDenied(source);
    const res = source === "camera" ? await ImagePicker.launchCameraAsync(PICK) : await ImagePicker.launchImageLibraryAsync(PICK);
    if (res.canceled || !res.assets?.[0]) return undefined;
    setAsset(res.assets[0]);
    setStep("describe");
    return undefined;
  };

  const analyse = async () => {
    setError(null);
    setStep("sending");
    let created;
    try {
      created = await visionService.create(asset, { description: description.trim(), consent_photo: "true", consent_dataset: dataset ? "true" : "false", lang: lang || "fr" });
      setStep("analysing");
      await visionService.analyze(created.id);
      let c = await visionService.get(created.id);
      for (let i = 0; i < 20 && ["uploaded", "processing"].includes(c.status); i += 1) {  // V2 engines may take longer
        await new Promise((r) => setTimeout(r, 1500));
        c = await visionService.get(created.id);
      }
      qc.setQueryData(["vision-case", created.id], c);
      qc.invalidateQueries({ queryKey: ["vision-history"] });
      router.replace(`/vision/${created.id}`);
    } catch (err) {
      const code = errorCode(err);
      if (created) {  // photo sent, analysis failed: the case can be opened again from the history
        qc.invalidateQueries({ queryKey: ["vision-history"] });
        router.replace(`/vision/${created.id}`);
        return;
      }
      setError(code === "network" ? t("vision.offline") : te(code));
      setStep("describe");
    }
  };

  if (!user) {
    return (
      <Screen padded={false}>
        <TopBar title={t("vision.title")} />
        <View style={{ padding: 16, gap: 12 }}>
          <Txt variant="small">{t("vision.loginRequired")}</Txt>
          <Btn variant="gradient" title={t("nav.login")} onPress={() => router.push("/login?from=/vision/new")} />
        </View>
      </Screen>
    );
  }

  return (
    <Screen padded={false}>
      <TopBar title={t("vision.title")} onBack={step === "describe" ? () => setStep("photo") : step === "photo" ? () => setStep("consent") : undefined} />
      <View style={{ padding: 16, paddingBottom: 32, gap: 14 }} testID="vision-new">
        {step === "consent" && (
          <Card style={{ gap: 12 }} testID="vision-consent">
            <Row gap={8}><ShieldCheck size={22} color={BRAND.electric} /><Txt variant="h3" style={{ flex: 1 }}>{t("vision.consentTitle")}</Txt></Row>
            {["consent1", "consent2", "consent3"].map((k) => (
              <Row key={k} gap={8} style={{ alignItems: "flex-start" }}><Lock size={14} color={BRAND.electric} style={{ marginTop: 3 }} /><Txt variant="small" style={{ flex: 1 }}>{t(`vision.${k}`)}</Txt></Row>
            ))}
            <Txt variant="tiny" muted>{t("vision.avoidPeople")}</Txt>
            <CheckRow checked={consent} onChange={setConsent} testID="vision-consent-photo"><Txt variant="small" style={{ flex: 1 }}>{t("vision.consentPhoto")}</Txt></CheckRow>
            <CheckRow checked={dataset} onChange={setDataset} testID="vision-consent-dataset"><Txt variant="small" style={{ flex: 1 }}>{t("vision.consentDataset")}</Txt></CheckRow>
            <Btn variant="gradient" title={t("vision.continue")} disabled={!consent} onPress={() => setStep("photo")} testID="vision-consent-next" />
          </Card>
        )}

        {step === "photo" && (
          <Card style={{ gap: 12 }} testID="vision-capture">
            <Txt variant="h3">{t("vision.entry")}</Txt>
            <Btn variant="gradient" icon={Camera} title={t("vision.camera")} onPress={() => pick("camera")} testID="vision-camera" />
            <Btn variant="outline" icon={ImagePlus} title={t("vision.gallery")} onPress={() => pick("gallery")} testID="vision-gallery" />
            {denied ? (
              <View style={{ gap: 8 }} testID="vision-denied">
                <Txt variant="small" color={BRAND.orange}>{t(denied === "camera" ? "vision.cameraDenied" : "vision.galleryDenied")}</Txt>
                <Btn small variant="outline" title={t("vision.settings")} onPress={() => Linking.openSettings()} />
              </View>
            ) : null}
          </Card>
        )}

        {step === "describe" && asset && (
          <View style={{ gap: 12 }} testID="vision-describe">
            <Txt variant="h3">{t("vision.checkTitle")}</Txt>
            <View style={{ height: 240, borderRadius: 12, overflow: "hidden", backgroundColor: "rgba(127,127,127,0.12)" }}>
              <Image source={{ uri: asset.uri }} style={{ width: "100%", height: "100%" }} contentFit="contain" accessibilityIgnoresInvertColors />
            </View>
            <Btn small variant="outline" title={t("vision.retake")} onPress={() => setStep("photo")} testID="vision-retake" />
            <Txt weight={700}>{t("vision.describe")}</Txt>
            <Input multiline value={description} onChangeText={setDescription} maxLength={500} placeholder={t("vision.describeHint")} style={{ minHeight: 100 }} testID="vision-description" />
            <Txt variant="tiny" muted>{t("vision.describeNote")}</Txt>
            {error ? <Txt variant="small" color={BRAND.orange} testID="vision-error">{error}</Txt> : null}
            <Btn variant="gradient" icon={Sparkles} title={t("vision.analyse")} onPress={analyse} testID="vision-analyse" />
          </View>
        )}

        {(step === "sending" || step === "analysing") && (
          <Card style={{ alignItems: "center", gap: 8, paddingVertical: 28 }} testID="vision-analysing">
            <Sparkles size={30} color={BRAND.electric} />
            <Txt variant="h3">{t(step === "sending" ? "vision.uploading" : "vision.analysing")}</Txt>
            <Txt variant="small" muted center>{t("vision.analysingText")}</Txt>
            <Loading />
          </Card>
        )}
      </View>
    </Screen>
  );
}
