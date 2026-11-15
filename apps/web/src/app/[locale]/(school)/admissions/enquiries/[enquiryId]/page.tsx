import { notFound } from "next/navigation";
import { EnquiryScreen } from "@/features/admissions/EnquiryScreen";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("admissions.detail.title"));

type Props = { params: Promise<{ locale: string; enquiryId: string }> };

/** ADR-0061 (FR-ENQ-004..FR-ENQ-030): one enquiry, its timeline and next steps. */
export default async function AdmissionsEnquiryPage({ params }: Props) {
  const { enquiryId } = await params;
  if (!UUID_PATTERN.test(enquiryId)) notFound();
  return <EnquiryScreen enquiryId={enquiryId} />;
}
