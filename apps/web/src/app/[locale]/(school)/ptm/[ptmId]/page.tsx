import { notFound } from "next/navigation";
import { PtmMeetingScreen } from "@/features/ptm/PtmMeetingScreen";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("ptm.meeting"));

type Props = { params: Promise<{ locale: string; ptmId: string }> };

/** Wave F7 (FR-PTM-009..FR-PTM-025): one meeting, its sections, slots, attendance and pack. */
export default async function PtmMeetingPage({ params }: Props) {
  const { ptmId } = await params;
  if (!UUID_PATTERN.test(ptmId)) notFound();
  return <PtmMeetingScreen ptmId={ptmId} />;
}
