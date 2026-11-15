import { CommitteesScreen } from "@/features/compliance/CommitteesScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("committees.title"));

/** FC-05 (ADR-0068): the committees register (owner, principal, office, auditor). */
export default function CommitteesPage() {
  return <CommitteesScreen />;
}
