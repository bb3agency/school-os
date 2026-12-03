import { notFound } from "next/navigation";
import { FindingDetailScreen } from "@/features/findings/FindingDetailScreen";
import { parseFindingFilters, type SearchParams } from "@/features/findings/filters";
import { pageMetadata } from "@/lib/metadata";
import { UUID_PATTERN } from "@/lib/validation";

export const generateMetadata = pageMetadata((t) => t("findings.title"));

type Props = {
  params: Promise<{ locale: string; findingId: string }>;
  searchParams: Promise<SearchParams>;
};

/** US-502, FR-DQ-020: one finding; resolve or accept it (another school's ID answers 404). */
export default async function FindingPage({ params, searchParams }: Props) {
  const { findingId } = await params;
  if (!UUID_PATTERN.test(findingId)) notFound();
  const query = await searchParams;
  return (
    <FindingDetailScreen
      findingId={findingId}
      from={query.from === "list" ? parseFindingFilters(query) : null}
    />
  );
}
