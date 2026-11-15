import { notFound } from "next/navigation";
import { CommitteeMeetingScreen } from "@/features/compliance/CommitteeMeetingScreen";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("committees.meeting.pageTitle"));

type Props = { params: Promise<{ locale: string; committeeId: string; meetingId: string }> };

/** FC-05 (FR-CMT-021): one meeting's minutes, attendees and action points; prints on A4. */
export default async function CommitteeMeetingPage({ params }: Props) {
  const { committeeId, meetingId } = await params;
  if (!UUID_PATTERN.test(committeeId) || !UUID_PATTERN.test(meetingId)) notFound();
  return <CommitteeMeetingScreen committeeId={committeeId} meetingId={meetingId} />;
}
