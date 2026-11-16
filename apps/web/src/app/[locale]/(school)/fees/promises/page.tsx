import { PromisesScreen } from "@/features/fees/PromisesScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("fees.promises.title"));

/** FR-FEE-255, FR-FEE-265: promises to pay that are due, broken or kept (FM-09). */
export default function FeePromisesPage() {
  return <PromisesScreen />;
}
