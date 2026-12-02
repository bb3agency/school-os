"use client";

// The idea is interior.dev's (MIT; see ../console/LICENSE-interior); rewritten without its
// measuring and springs.

import { useTranslations } from "next-intl";
import { Icon } from "./Icon";

/**
 * "3 new" over a list that the person is reading: something arrived, and it is shown only when
 * asked for, so rows never move under a finger or a screen reader.
 *
 *   <NewItemsPill count={arrived} onShow={() => list.refetch()} />
 *
 * Put it just above the list; it sticks below the top bar while the list scrolls. The count is
 * announced politely once. For a list the person is not reading (a home card), just refetch.
 */
export function NewItemsPill({ count, onShow }: { count: number; onShow: () => void }) {
  const t = useTranslations("ui.newItems");
  return (
    <div
      role="status"
      data-print="hide"
      className="pointer-events-none sticky top-16 z-20 flex justify-center"
    >
      {count > 0 ? (
        <button
          type="button"
          onClick={onShow}
          className="bar-in pressable pointer-events-auto my-2 inline-flex min-h-9 items-center gap-1.5 rounded-full border border-accent bg-accent px-4 text-sm font-semibold text-on-accent shadow-popover hover:bg-accent-strong pointer-coarse:min-h-11"
        >
          <Icon name="arrowUp" className="size-4" />
          {t("show", { count })}
        </button>
      ) : null}
    </div>
  );
}
