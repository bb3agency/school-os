import { ReferralsScreen } from "@/features/compliance/ReferralsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("wellbeingReferrals.title"));

/** ADR-0062: the restricted student wellbeing referral register (principal, counsellor). */
export default function WellbeingReferralsPage() {
  return <ReferralsScreen />;
}
