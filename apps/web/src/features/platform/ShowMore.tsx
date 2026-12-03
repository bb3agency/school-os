"use client";

import { LoadMore } from "@/components/ui/LoadMore";
import type { PagedList } from "./data";

/** The kit's "Show more" under a cursor-paged operator list, with how many are shown (R-14). */
export function ShowMore({ list }: { list: PagedList<unknown> }) {
  const shown = list.state.status === "ready" ? list.state.data.length : 0;
  return (
    <div className="pt-3 empty:hidden">
      <LoadMore
        shown={shown}
        hasMore={list.hasMore}
        loading={list.loadingMore}
        onMore={list.loadMore}
      />
    </div>
  );
}
