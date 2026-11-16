import { notFound } from "next/navigation";
import { PlanScreen } from "@/features/exam-schedule/PlanScreen";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("examSchedule.planView.crumb"));

type Props = { params: Promise<{ locale: string; planId: string }> };

/** Wave F10 (FR-EXM-017..FR-EXM-020, FR-EXM-034): one session's seating plan. */
export default async function SeatingPlanPage({ params }: Props) {
  const { planId } = await params;
  if (!UUID_PATTERN.test(planId)) notFound();
  return <PlanScreen planId={planId} />;
}
