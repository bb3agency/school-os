import { notFound } from "next/navigation";
import { CommitteeDetailScreen } from "@/features/compliance/CommitteeDetailScreen";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("committees.title"));

type Props = { params: Promise<{ locale: string; committeeId: string }> };

/** FC-05 (FR-CMT-006): one committee, its members and meetings; prints its composition. */
export default async function CommitteePage({ params }: Props) {
  const { committeeId } = await params;
  if (!UUID_PATTERN.test(committeeId)) notFound();
  return <CommitteeDetailScreen committeeId={committeeId} />;
}
