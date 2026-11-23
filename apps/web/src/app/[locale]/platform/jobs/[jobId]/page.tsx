import { notFound } from "next/navigation";
import { JobDetailScreen } from "@/features/platform/jobs/JobDetailScreen";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("platform.jobs.title"));

type Props = { params: Promise<{ locale: string; jobId: string }> };

/** Wave F15, FR-PLT-118..119: one platform job (invoice run, audit chain check), read-only. */
export default async function PlatformJobPage({ params }: Props) {
  const { jobId } = await params;
  if (!UUID_PATTERN.test(jobId)) notFound();
  return <JobDetailScreen jobId={jobId} />;
}
