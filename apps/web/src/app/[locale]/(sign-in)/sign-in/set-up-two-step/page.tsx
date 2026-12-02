import { setUpTwoStepPage, setUpMetadata } from "@/features/sign-in/pages";

/** School staff (FR-ACC-034); see features/sign-in/pages.tsx. */
export const generateMetadata = setUpMetadata;

export default setUpTwoStepPage("staff");
