import { notFound } from "next/navigation";
import { TrainingScreen } from "@/features/staff/TrainingScreen";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("staffRegister.training.title"));

type Props = { params: Promise<{ locale: string; trainingId: string }> };

/** ADR-0067 (FR-STF-023): one training and who attended. */
export default async function StaffTrainingPage({ params }: Props) {
  const { trainingId } = await params;
  if (!UUID_PATTERN.test(trainingId)) notFound();
  return <TrainingScreen trainingId={trainingId} />;
}
