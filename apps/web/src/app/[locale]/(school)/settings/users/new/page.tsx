import { AddPersonScreen } from "@/features/users/AddPersonScreen";
import { pageMetadata } from "@/lib/metadata";
import { staffIdFrom } from "@/features/users/staff-param";

type Props = { searchParams: Promise<Record<string, string | string[] | undefined>> };

export const generateMetadata = pageMetadata((t) => t("school.users.add.title"));

/** US-102, FR-ACC-060..065: add a person (POST /users); `?staff=` from the staff register. */
export default async function AddPersonPage({ searchParams }: Props) {
  return <AddPersonScreen staffId={staffIdFrom((await searchParams).staff)} />;
}
