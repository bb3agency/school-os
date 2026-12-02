"use client";

import { useRef, type ComponentProps } from "react";
import { cn } from "@/lib/cn";
import { useArrivals } from "@/lib/use-feel";

/*
 * Lists whose new rows settle in (docs/17 §5.5, FR-UI-044): a row added to a list already on
 * screen rises in over 200ms (`useArrivals`); the first load, sorting and paging never move.
 */

/** A bare `<tbody>` for tables that draw their own rows (`DataTableV2`). */
export function LiveBody(props: Omit<ComponentProps<"tbody">, "ref">) {
  const ref = useRef<HTMLTableSectionElement>(null);
  useArrivals(ref);
  return <tbody ref={ref} {...props} />;
}

/** A bare `<ul>` (the stacked rows on phones, notification lists). */
export function LiveList(props: Omit<ComponentProps<"ul">, "ref">) {
  const ref = useRef<HTMLUListElement>(null);
  useArrivals(ref);
  return <ul ref={ref} {...props} />;
}

/** The body of `Table`: hairlines between rows and a tint on hover. */
export function TBody({ className, ...props }: Omit<ComponentProps<"tbody">, "ref">) {
  return (
    <LiveBody
      className={cn("divide-y divide-border [&>tr:hover]:bg-surface-hover", className)}
      {...props}
    />
  );
}
