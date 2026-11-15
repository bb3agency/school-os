import { AiDataScreen } from "@/features/admin/AiDataScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("aiData.title"));

/** D89 (FR-KB-118..FR-KB-121): GET /knowledge/data-handling (`kb.ask` or settings.manage). */
export default function AiDataPage() {
  return <AiDataScreen />;
}
