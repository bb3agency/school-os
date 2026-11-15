import { SubjectsScreen } from "@/features/subjects/SubjectsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("subjects.title"));

/** FT-02 (FR-MRK-026..029, 036, 037): each class's subjects and the old subject names in marks. */
export default function SubjectsPage() {
  return <SubjectsScreen />;
}
