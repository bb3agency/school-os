import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { isDevUiEnabled } from "@/features/dev-ui/enabled";
import { UiReference } from "@/features/dev-ui/UiReference";
import { teluguEnabled } from "@/i18n/languages";
import { pageMetadata } from "@/lib/metadata";
import { ClientMessages } from "@/i18n/ClientMessages";

const uiMetadata = pageMetadata((t) => t("devUi.title"));

export async function generateMetadata(props: {
  params: Promise<{ locale: string }>;
}): Promise<Metadata> {
  return isDevUiEnabled() ? uiMetadata(props) : {};
}

/**
 * LOCAL DEVELOPMENT ONLY: the living design-system reference (every UI primitive and
 * variant with synthetic content). A 404 unless `next dev` serves this computer
 * (features/dev-ui/enabled.ts), so production builds never render it and nothing links to it.
 */
export default function DevUiPage() {
  if (!isDevUiEnabled()) notFound();
  return (
    <ClientMessages scope="dev">
      <UiReference telugu={teluguEnabled()} />
    </ClientMessages>
  );
}
