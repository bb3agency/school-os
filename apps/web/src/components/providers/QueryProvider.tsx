"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { isTransientError } from "@/lib/bff/errors";

/**
 * TanStack Query for client components that read through the BFF. Conservative defaults
 * for slow office connections: one retry, no refetch on every window focus.
 *
 * `networkMode: "always"`: TanStack's own default holds every request back while the computer is
 * offline. A page opened then showed its loading state for as long as the line was down, and a
 * press on "Save" said "Working…" and was sent by itself later. Now the request fails at once, the
 * page says so with "Try again", what was typed stays, and what failed is read again by itself when
 * the line is back (FR-SHW-065).
 *
 * Only what failed is read again. A read the person did not ask for slides the idle timeout all the
 * same, so on patchy Wi-Fi an unattended office PC would stay signed in each time the connection
 * came back (FR-DDA-425, FR-IAM-003).
 */
export function QueryProvider({ children }: { children: ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 30_000,
            retry: 1,
            refetchOnWindowFocus: false,
            networkMode: "always",
            refetchOnReconnect: (query) =>
              query.state.status === "error" && isTransientError(query.state.error) && "always",
          },
          mutations: { retry: 0, networkMode: "always" },
        },
      }),
  );
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
