import { SubjectTeachersScreen } from "@/features/subjects/SubjectTeachersScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("subjects.teachers.title"));

/** FT-02 (ADR-0060; FR-MRK-030, 031): who enters the marks of each subject in a section. */
export default function SubjectTeachersPage() {
  return <SubjectTeachersScreen />;
}
