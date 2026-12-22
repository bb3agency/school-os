"use client";

import { useTranslations } from "next-intl";
import { useEffect, useState, type ComponentType } from "react";
import { ApiErrorAlert } from "./ApiErrorAlert";
import { Button } from "./Button";

export interface LazyPartOptions<P extends object> {
  /** Shown until the part is there (default: nothing). It gets the part's props. */
  Waiting?: ComponentType<P>;
  /** `Waiting` says enough by itself (an answer as plain text): no message when it fails. */
  quiet?: boolean;
}

/**
 * A part of a page that loads when it is first shown (a dialog, an import from a sheet, a panel
 * few people open), for `const X = lazyPart(() => import("./X").then((module) => module.X))`.
 *
 * Not `React.lazy`: when its script does not come (the line dropped, or a new release took the old
 * file away) that gives up for good and replaces the whole page, with everything typed on it. This
 * says so in the part's own place, with "Try again" that really asks again; the rest of the page
 * stays as it is (FR-SHW-063). Once loaded, the part shows at once.
 */
export function lazyPart<P extends object>(
  load: () => Promise<ComponentType<P>>,
  { Waiting, quiet = false }: LazyPartOptions<P> = {},
): ComponentType<P> {
  let loaded: ComponentType<P> | null = null;

  return function LazyPart(props: P) {
    const [Part, setPart] = useState<ComponentType<P> | null>(() => loaded);
    const [error, setError] = useState<unknown>(undefined);
    const [attempt, setAttempt] = useState(0);
    const t = useTranslations("common");

    useEffect(() => {
      if (loaded) return;
      let live = true;
      load().then(
        (part) => {
          loaded = part;
          if (live) setPart(() => part);
        },
        (failure: unknown) => {
          if (live) setError(failure);
        },
      );
      return () => {
        live = false;
      };
    }, [attempt]);

    if (Part) return <Part {...props} />;
    if (error === undefined || quiet) return Waiting ? <Waiting {...props} /> : null;
    return (
      <div className="space-y-3">
        <ApiErrorAlert error={error} />
        <Button
          variant="secondary"
          size="sm"
          onClick={() => {
            setError(undefined);
            setAttempt((value) => value + 1);
          }}
        >
          {t("retry")}
        </Button>
      </div>
    );
  };
}
