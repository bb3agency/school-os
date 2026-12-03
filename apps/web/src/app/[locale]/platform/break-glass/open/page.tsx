import { OpenSchoolScreen } from "@/features/platform/OpenSchool";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("platform.breakGlass.open.title"));

type Props = { searchParams: Promise<Record<string, string | string[] | undefined>> };

const text = (value: string | string[] | undefined) => (typeof value === "string" ? value : "");

/** docs/16 §5.15: POST /platform/break-glass-requests/{id}/handover, then to the school's host. */
export default async function OpenSchoolPage({ searchParams }: Props) {
  const params = await searchParams;
  return <OpenSchoolScreen requestId={text(params.request)} challenge={text(params.challenge)} />;
}
