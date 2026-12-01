// V01 (VISION home: how it works, what happens to the photo) + V12 (history).
import { View } from "react-native";
import { router } from "expo-router";
import { Camera, Info } from "lucide-react-native";
import { useAuth, useConfig } from "@/hooks/auth";
import { useI18n } from "@/i18n";
import { VisionHistory } from "@/components/vision";
import { alpha, BRAND } from "@/theme";
import { Btn, Card, Row, Screen, Section, TopBar, Txt } from "@/ui";

export default function VisionHome() {
  const { t } = useI18n();
  const { user } = useAuth();
  const { flag } = useConfig();
  const how = t("vision.how");
  const steps = Array.isArray(how) ? how : [];
  return (
    <Screen padded={false}>
      <TopBar title={t("vision.title")} />
      <View style={{ padding: 16, paddingBottom: 32, gap: 16 }} testID="vision-home">
        {!flag("vision") ? <Card><Txt variant="small">{t("errors.feature_disabled")}</Txt></Card> : (
          <>
            <Card style={{ gap: 12 }}>
              <Row gap={12}>
                <View style={{ width: 48, height: 48, borderRadius: 14, backgroundColor: alpha(BRAND.pink, 0.15), alignItems: "center", justifyContent: "center" }}>
                  <Camera size={24} color={BRAND.pink} />
                </View>
                <Txt variant="h3" style={{ flex: 1 }}>{t("vision.entry")}</Txt>
              </Row>
              <Txt variant="small" muted>{t("vision.entryText")}</Txt>
              {steps.map((s, i) => (
                <Row key={s} gap={10} style={{ alignItems: "flex-start" }}>
                  <View style={{ width: 24, height: 24, borderRadius: 12, backgroundColor: BRAND.pink, alignItems: "center", justifyContent: "center" }}><Txt variant="tiny" weight={800} color="#fff">{i + 1}</Txt></View>
                  <Txt variant="small" style={{ flex: 1 }}>{s}</Txt>
                </Row>
              ))}
              <Row gap={6} style={{ alignItems: "flex-start" }}><Info size={14} color={BRAND.electric} /><Txt variant="tiny" muted style={{ flex: 1 }}>{t("vision.v1Note")}</Txt></Row>
              {user ? <Btn variant="gradient" icon={Camera} title={t("vision.start")} onPress={() => router.push("/vision/new")} testID="vision-start" />
                : (
                  <>
                    <Txt variant="small">{t("vision.loginRequired")}</Txt>
                    <Btn variant="gradient" title={t("nav.login")} onPress={() => router.push("/login?from=/vision")} />
                  </>
                )}
            </Card>
            {user ? <Section title={t("vision.history")}><VisionHistory /></Section> : null}
          </>
        )}
      </View>
    </Screen>
  );
}
