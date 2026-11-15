import { GroupsScreen } from "@/features/platform/groups/GroupsScreen";
import { pageMetadata } from "@/lib/metadata";

export const generateMetadata = pageMetadata((t) => t("platform.groups.title"));

/** FA-09, ADR-0069, FR-PLT-035: trusts and societies that run several schools. */
export default function PlatformGroupsPage() {
  return <GroupsScreen />;
}
