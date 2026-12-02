import type { ReactNode } from "react";
import { Icon } from "@/components/ui/Icon";

/**
 * What a list is based on when nobody has checked it against the official text. Always said, in
 * full, under the list it is about: above it, the same box on five pages pushed the work off the
 * first screen and was no longer read.
 */
export function GuidanceNote({ title, children }: { title: string; children: ReactNode }) {
  return (
    <p className="flex max-w-prose gap-2 text-sm text-ink-muted">
      <Icon name="info" className="mt-0.5 size-4 shrink-0" />
      <span>
        <strong className="font-semibold text-ink">{title}</strong>. {children}
      </span>
    </p>
  );
}
