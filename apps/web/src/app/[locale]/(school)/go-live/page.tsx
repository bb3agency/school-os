import { GoLiveScreen } from "@/features/golive/GoLiveScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("goLive.title"));

/** FA-11 school side (FR-ONB-001..020): the go-live checklist (owner, principal, office admin). */
export default function GoLivePage() {
  return <GoLiveScreen />;
}
