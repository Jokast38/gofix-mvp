// One VISION case: indicative result, safety, trade, questions, then AI MATCH (V07-V11), or its detail once sent (V12).
import { View } from "react-native";
import { useLocalSearchParams } from "expo-router";
import { useQuery } from "@tanstack/react-query";
import { visionService } from "@/api/services";
import { useI18n } from "@/i18n";
import { VisionCaseView } from "@/components/vision";
import { Btn, Card, Loading, Screen, TopBar, Txt } from "@/ui";

export default function VisionCaseScreen() {
  const { id } = useLocalSearchParams();
  const { t } = useI18n();
  const { data, isLoading, isError, refetch } = useQuery({ queryKey: ["vision-case", id], queryFn: () => visionService.get(id), enabled: Boolean(id) });
  const retry = async () => { await visionService.analyze(id); refetch(); };
  return (
    <Screen padded={false}>
      <TopBar title={t("vision.title")} />
      <View style={{ padding: 16, paddingBottom: 32 }}>
        {isLoading ? <Loading /> : isError || !data ? (
          <Card style={{ gap: 10 }}><Txt>{t("errors.not_found")}</Txt><Btn small title={t("vision.retry")} onPress={() => refetch()} /></Card>
        ) : data.status === "failed" || data.status === "uploaded" ? (
          <Card style={{ gap: 10 }} testID="vision-failed">
            <Txt>{t("vision.failed")}</Txt>
            <Btn small variant="gradient" title={t("vision.retry")} onPress={retry} testID="vision-retry" />
          </Card>
        ) : (
          <VisionCaseView key={`${data.id}-${data.category_key || ""}`} data={data} />
        )}
      </View>
    </Screen>
  );
}
