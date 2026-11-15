import { notFound } from "next/navigation";
import { PersonScreen } from "@/features/staff/PersonScreen";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("staffRegister.person.title"));

type Props = { params: Promise<{ locale: string; staffId: string }> };

/** ADR-0067 (FR-STF-005, FR-STF-013): one person, their details and verifications. */
export default async function StaffPersonPage({ params }: Props) {
  const { staffId } = await params;
  if (!UUID_PATTERN.test(staffId)) notFound();
  return <PersonScreen staffId={staffId} />;
}
