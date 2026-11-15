import { PolicyTemplatesScreen } from "@/features/compliance/PolicyTemplatesScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("policyTemplates.title"));

/** D89 (FR-KB-122..FR-KB-125): policy texts to start from, such as "Use of AI tools by staff". */
export default function PolicyTemplatesPage() {
  return <PolicyTemplatesScreen />;
}
