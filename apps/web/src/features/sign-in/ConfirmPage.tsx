"use client";

import { useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { signedInAs, StepUpForm, type StepUpKind, type Who } from "@/components/session/StepUpForm";
import { buttonClasses } from "@/components/ui/Button";
import { Link } from "@/i18n/navigation";
import { goTo } from "./client";
import { SignInHeading } from "./SignInShell";

/** The whole-page form of "Confirm it's you"; then back to where the person was. */
export function ConfirmPage({ kind, next }: { kind: StepUpKind; next: string }) {
  const t = useTranslations("errors.stepUp");
  const tc = useTranslations("common");
  const [who, setWho] = useState<Who>(null);
  useEffect(() => {
    void signedInAs(kind).then(setWho);
  }, [kind]);
  return (
    <>
      <SignInHeading title={t("title")}>{t("pageBody")}</SignInHeading>
      <StepUpForm
        kind={kind}
        who={who}
        onConfirmed={() => goTo(next)}
        onSomeoneElse={() => goTo(kind === "operator" ? "/platform" : "/")}
        cancel={
          <Link href={next} className={buttonClasses("secondary")}>
            {tc("cancel")}
          </Link>
        }
      />
    </>
  );
}
