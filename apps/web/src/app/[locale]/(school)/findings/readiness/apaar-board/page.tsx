import { ApaarBoardScreen } from "@/features/apaar-board/ApaarBoardScreen";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("apaarBoard.title"));

type Props = { searchParams: Promise<Record<string, string | string[] | undefined>> };

/** FR-APC-008..020: APAAR on board forms, the "will block the form" list per section. */
export default async function ApaarBoardPage({ searchParams }: Props) {
  const query = await searchParams;
  const section =
    typeof query.section === "string" && UUID_PATTERN.test(query.section) ? query.section : null;
  return <ApaarBoardScreen sectionId={section} />;
}
