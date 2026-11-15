import { ContactChangesScreen } from "@/features/messaging/ContactChangesScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("messaging.contacts.title"));

/** FP-06 (FR-MSG-081..085): number change requests and the numbers to check. */
export default function NumbersPage() {
  return <ContactChangesScreen />;
}
