import { WhatsAppRelayScreen } from "@/features/platform/relay/WhatsAppRelayScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("platform.whatsappRelay.title"));

/** ADR-0070, ADR-0072 (FR-DED-023..027): the WhatsApp relay of each dedicated school. */
export default function PlatformWhatsAppRelayPage() {
  return <WhatsAppRelayScreen />;
}
