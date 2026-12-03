"use client";

import { pollHeaders } from "@/lib/bff/poll";
import { useQuery, type Query } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { runPollDelay } from "@/lib/poll-delay";
import { AuthRedirectError } from "@/lib/bff/fetch";
import {
  ApiError,
  isTransientError,
  listAll,
  NotAvailableError,
  toLoadable,
  unwrap,
  useBffClient,
} from "@/lib/bff/query";
import { StepUpCancelledError } from "@/lib/bff/step-up";
import type { Loadable } from "@/lib/loadable";
import { EVERY_FILE, type DocumentListFilters } from "./filters";
import {
  isVersionBusy,
  type DocumentDetail,
  type DocumentRow,
  type DocumentVersion,
  type Purpose,
} from "./types";
import { checkedFileUrl } from "@/lib/open-file-url";

/** Query-key roots; uploads, ACL changes and deletes invalidate `all`. */
export const DOCUMENT_KEYS = {
  all: ["staff", "documents"],
  list: (filters: DocumentListFilters, cursor: string | undefined, query = "") =>
    ["staff", "documents", "list", filters, cursor ?? null, query] as const,
  one: (id: string) => ["staff", "documents", "one", id] as const,
  roles: ["staff", "documents", "roles"],
  members: ["staff", "documents", "members"],
} as const;

/**
 * Pause before asking again while a version is being checked: 2 s, 3 s, 4.5 s … at most 15 s
 * (slow office links). Tests shorten it.
 */
let pollDelay: (attempt: number) => number = runPollDelay;
export function setDocumentPollDelayForTesting(delay: ((attempt: number) => number) | null): void {
  pollDelay = delay ?? runPollDelay;
}

type WithVersion = { current_version: Pick<DocumentVersion, "status"> | null };

/** Next poll: a delay while any current version is still being checked, else `false`. */
export function documentRefetchInterval(
  rows: readonly WithVersion[] | undefined,
  attempt: number,
  failed = false,
): number | false {
  if (failed || !rows) return false;
  return rows.some((row) => row.current_version && isVersionBusy(row.current_version.status))
    ? pollDelay(attempt)
    : false;
}

function interval<T>(pick: (data: T) => readonly WithVersion[]) {
  return (query: Query<T, Error, T, readonly unknown[]>) => {
    const data = query.state.data;
    return documentRefetchInterval(
      data === undefined ? undefined : pick(data),
      query.state.dataUpdateCount,
      // A transient failure keeps polling: the screen still shows the old state (XO-07).
      query.state.status === "error" && !isTransientError(query.state.error),
    );
  };
}

function retry(count: number, error: unknown): boolean {
  return (
    count < 1 &&
    !(error instanceof NotAvailableError) &&
    !(error instanceof AuthRedirectError) &&
    !(error instanceof StepUpCancelledError) &&
    !(error instanceof ApiError && error.status < 500)
  );
}

export interface DocumentPage {
  data: DocumentRow[];
  next_cursor: string | null;
}

/** Documents per page of the list (cursor paging, docs/09 §2). */
export const DOCUMENT_PAGE_SIZE = 25;

/**
 * GET /documents (filtered by ACL and scopes in the API), newest first. With `words` typed, POST
 * /documents/search: a title can name a child, so the words travel in the body (SEC-008).
 */
export function useDocumentList(
  filters: DocumentListFilters,
  cursor: string | undefined,
  enabled: boolean,
  words = "",
): Loadable<DocumentPage> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: DOCUMENT_KEYS.list(filters, cursor, words),
    queryFn: (context) => {
      const wanted = {
        limit: DOCUMENT_PAGE_SIZE,
        ...(cursor ? { cursor } : {}),
        ...(filters.purpose === null
          ? { library: true }
          : filters.purpose === EVERY_FILE
            ? {}
            : { purpose: filters.purpose }),
        ...(filters.docType ? { doc_type: filters.docType } : {}),
        ...(filters.status ? { status: filters.status } : {}),
      };
      return words
        ? unwrap(
            api.POST("/api/v1/documents/search", {
              headers: pollHeaders(context),
              body: { query: words, library: false, ...wanted },
            }),
          )
        : unwrap(
            api.GET("/api/v1/documents", {
              headers: pollHeaders(context),
              params: { query: wanted },
            }),
          );
    },
    enabled,
    refetchInterval: interval<DocumentPage>((page) => page.data),
    refetchIntervalInBackground: false,
    retry,
  });
  return toLoadable(query);
}

/** The document a record already links to (title null when the viewer may not see it). */
export interface LinkedDocument {
  id: string;
  title?: string | null;
}

/**
 * What people put in Documents themselves. The PDFs SchoolOS makes (fee receipts, certificates,
 * report cards) and the student evidence are documents too: thousands a year, newest first, so a
 * picker of "every document" was full of receipts and never reached the fire NOC.
 */
const GENERAL_PURPOSES = ["circular", "policy", "other"] as const satisfies readonly Purpose[];

/**
 * Options for "choose a document" in a form: every document of the purpose (null: the general
 * ones), not the first page of 25, and the one already linked from the very first render. An
 * uncontrolled select whose option arrives later stays empty, so saving another field removed the
 * linked document. `problem` says that the list could not be read, instead of "no document".
 */
export function useDocumentOptions(
  filters: Omit<DocumentListFilters, "purpose"> & { purpose: Purpose | null },
  linked: LinkedDocument | null | undefined,
  linkedFallback: string,
): {
  ready: boolean;
  problem: string | undefined;
  options: Array<{ value: string; label: string }>;
} {
  const api = useBffClient("staff");
  const tc = useTranslations("common");
  const query = useQuery({
    queryKey: [...DOCUMENT_KEYS.all, "options", filters],
    queryFn: async () => {
      const purposes: readonly Purpose[] = filters.purpose ? [filters.purpose] : GENERAL_PURPOSES;
      const lists = await Promise.all(
        purposes.map((purpose) =>
          listAll((cursor) =>
            unwrap(
              api.GET("/api/v1/documents", {
                params: {
                  query: {
                    limit: 200,
                    purpose,
                    ...(cursor ? { cursor } : {}),
                    ...(filters.docType ? { doc_type: filters.docType } : {}),
                    ...(filters.status ? { status: filters.status } : {}),
                  },
                },
              }),
            ),
          ),
        ),
      );
      const byId = new Map(lists.flat().map((row) => [row.id, row]));
      // Newest first, as each list is (document ids are in time order).
      return [...byId.values()].sort((a, b) => (a.id < b.id ? 1 : -1));
    },
    // FR-FIT-101: a scan uploaded in another tab while the form is open is there on coming back.
    refetchOnWindowFocus: "always",
    retry,
  });
  const rows = query.data ?? [];
  const options = rows.map((row) => ({ value: row.id, label: row.title }));
  if (linked && !rows.some((row) => row.id === linked.id)) {
    options.unshift({ value: linked.id, label: linked.title ?? linkedFallback });
  }
  return {
    ready: !query.isPending,
    problem: query.data === undefined && query.isError ? tc("documentsNotLoaded") : undefined,
    options,
  };
}

/** GET /documents/{id} with its versions; polls while a version is being checked. */
export function useDocument(documentId: string, enabled: boolean): Loadable<DocumentDetail> {
  const api = useBffClient("staff");
  const query = useQuery({
    queryKey: DOCUMENT_KEYS.one(documentId),
    queryFn: (context) =>
      unwrap(
        api.GET("/api/v1/documents/{document_id}", {
          headers: pollHeaders(context),
          params: { path: { document_id: documentId } },
        }),
      ),
    enabled,
    refetchInterval: interval<DocumentDetail>((one) => [
      ...one.versions.map((version) => ({ current_version: version })),
    ]),
    refetchIntervalInBackground: false,
    retry,
  });
  return toLoadable(query);
}

const PAGE = { limit: 200 } as const;
/** One page of a picker list from `cursor`; listAll reads every page (WEB-05). */
const page = (cursor: string | undefined) => (cursor ? { ...PAGE, cursor } : PAGE);

/** GET /roles (needs user.manage): custom roles and their names. */
export function useSchoolRoles(enabled: boolean) {
  const api = useBffClient("staff");
  return useQuery({
    queryKey: DOCUMENT_KEYS.roles,
    queryFn: () =>
      listAll((cursor) => unwrap(api.GET("/api/v1/roles", { params: { query: page(cursor) } }))),
    enabled,
    staleTime: 10 * 60_000,
    retry: false,
  });
}

/** GET /users (needs user.manage): staff names for "who can see it". */
export function useSchoolMembers(enabled: boolean) {
  const api = useBffClient("staff");
  return useQuery({
    queryKey: DOCUMENT_KEYS.members,
    queryFn: () =>
      listAll((cursor) => unwrap(api.GET("/api/v1/users", { params: { query: page(cursor) } }))),
    enabled,
    staleTime: 5 * 60_000,
    retry: false,
  });
}

/**
 * Open a short-lived download link. The presigned URL (≤ 5 minutes, always an attachment) is
 * used once, right away: never kept in state, storage or logs. Tests replace the opener
 * (jsdom cannot navigate).
 */
let openDownload: (url: string) => void = (url) => window.location.assign(url);
export function setDocumentDownloadOpenerForTesting(opener: ((url: string) => void) | null): void {
  openDownload = opener ?? ((url) => window.location.assign(url));
}
export function startDocumentDownload(url: string): void {
  // Only an https link (WS-03); anything else is the caller's usual error.
  openDownload(checkedFileUrl(url));
}
