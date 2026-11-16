import { EligibilityScreen } from "@/features/attendance-eligibility/EligibilityScreen";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("attendanceEligibility.title"));

type Props = { searchParams: Promise<Record<string, string | string[] | undefined>> };

/** FT-07 (FR-ATT-039..FR-ATT-044): board attendance eligibility per section. */
export default async function AttendanceEligibilityPage({ searchParams }: Props) {
  const query = await searchParams;
  const section =
    typeof query.section === "string" && UUID_PATTERN.test(query.section) ? query.section : null;
  return <EligibilityScreen sectionId={section} belowOnly={query.below === "1"} />;
}
