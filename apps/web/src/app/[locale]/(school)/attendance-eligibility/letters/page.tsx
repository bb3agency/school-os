import { LettersScreen } from "@/features/attendance-eligibility/LettersScreen";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("attendanceEligibility.letters.title"));

type Props = { searchParams: Promise<Record<string, string | string[] | undefined>> };

/** FT-07 (FR-ATT-067, FR-ATT-068, FR-ATT-080): the attendance letter register and one issue. */
export default async function AttendanceLettersPage({ searchParams }: Props) {
  const query = await searchParams;
  const batch =
    typeof query.batch === "string" && UUID_PATTERN.test(query.batch) ? query.batch : null;
  return <LettersScreen batchId={batch} />;
}
