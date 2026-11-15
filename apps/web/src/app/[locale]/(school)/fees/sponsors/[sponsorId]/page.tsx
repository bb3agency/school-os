import { notFound } from "next/navigation";
import { SponsorDetailScreen } from "@/features/fees/SponsorDetailScreen";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("fees.sponsors.detailTitle"));

type Props = { params: Promise<{ locale: string; sponsorId: string }> };

/** FM-11 (FR-FEE-209..217): one sponsor's statement, sponsorships and payments. */
export default async function FeeSponsorPage({ params }: Props) {
  const { sponsorId } = await params;
  if (!UUID_PATTERN.test(sponsorId)) notFound();
  return <SponsorDetailScreen sponsorId={sponsorId} />;
}
