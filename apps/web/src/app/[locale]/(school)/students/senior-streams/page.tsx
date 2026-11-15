import { SeniorStreamsScreen } from "@/features/senior-secondary/SeniorStreamsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("seniorSecondary.streams.title"));

/** ADR-0071 (FR-SNR-012..017): the school's Class XI and XII streams and their CBSE subjects. */
export default function SeniorStreamsPage() {
  return <SeniorStreamsScreen />;
}
