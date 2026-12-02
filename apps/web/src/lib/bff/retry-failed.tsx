"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";

/**
 * "Try again" under "We couldn't load this information" (FR-UX-OFF-030): reads again whatever
 * failed on this page, so a dropped connection never needs a reload that loses the rest of the
 * page. For transient failures only; "no access" and "not found" are answers.
 */
export function RetryFailed() {
  const tc = useTranslations("common");
  const queryClient = useQueryClient();
  return (
    <Button
      variant="secondary"
      size="sm"
      className="mt-3"
      onClick={() =>
        void queryClient.refetchQueries({
          type: "active",
          predicate: (query) => query.state.status === "error",
        })
      }
    >
      <Icon name="refresh" className="size-4" />
      {tc("retry")}
    </Button>
  );
}
