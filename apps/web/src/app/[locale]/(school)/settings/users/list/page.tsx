import { AddPeopleScreen } from "@/features/users/AddPeopleScreen";
import { pageMetadata } from "@/lib/metadata";

type Props = { searchParams: Promise<Record<string, string | string[] | undefined>> };

export const generateMetadata = pageMetadata((t) => t("school.users.list.title"));

/** FR-ACC-064, FR-ACC-065: add a list of people (POST /users/batch); `?from=staff-register`. */
export default async function AddPeoplePage({ searchParams }: Props) {
  return <AddPeopleScreen fromRegister={(await searchParams).from === "staff-register"} />;
}
