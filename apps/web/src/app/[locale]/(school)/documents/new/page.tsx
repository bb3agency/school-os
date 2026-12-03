import { NewDocumentScreen } from "@/features/documents/NewDocumentScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("documents.new.title"));

type Props = { searchParams: Promise<Record<string, string | string[] | undefined>> };

/**
 * US-701 AC1..AC2, FR-DOC-001..005: upload a document through the presigned flow.
 * `?type=circular` (the Circulars page): a circular, given to someone in the same form.
 */
export default async function NewDocumentPage({ searchParams }: Props) {
  const { type } = await searchParams;
  return <NewDocumentScreen circular={type === "circular"} />;
}
