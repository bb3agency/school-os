"use client";

import type { ApiClient, components } from "@schoolos/api-client";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { untilAnswered } from "@/lib/bff/until-answered";
import type { Loadable } from "@/lib/loadable";
import { ifMatch, RC_KEYS } from "./data";

/**
 * Report card parent links (FR-PUB-017..FR-PUB-030; ADR-0046 amendment of 2026-11-15) through
 * the BFF. The school's switch needs `report_card.approve` (the principal); sharing needs
 * `report_card.share` (principal and office everywhere, class teachers in their sections). These
 * values only decide what the screens offer; the API checks every call.
 */

type S = components["schemas"];
export type LinkSettings = S["ParentLinkSettingsOut"];
export type BatchShare = S["ReportCardBatchShareOut"];
export type CardShare = S["ReportCardCardShareOut"];
export type ParentLink = S["ReportCardParentLinkOut"];
export type MessagesPreview = S["ReportCardMessagesPreviewOut"];
export type MessagesSent = S["ReportCardMessagesOut"];

export const SHARE_PERM = "report_card.share";

/** Guardian reasons a preview can leave someone out for, in display order. */
export const SHARE_GUARDIAN_REASONS = [
  "no_optin",
  "opted_out",
  "optin_for_other_number",
  "no_mobile_number",
  "already_sent",
] as const;

export const SHARE_KEYS = {
  settings: [...RC_KEYS.all, "parent-links", "settings"] as const,
  batch: (batchId: string) => [...RC_KEYS.all, "parent-links", "batch", batchId] as const,
  card: (cardId: string) => [...RC_KEYS.all, "parent-links", "card", cardId] as const,
};

export function useLinkSettings(enabled: boolean): Loadable<LinkSettings> {
  const api = useBffClient("staff");
  return useApiQuery(
    SHARE_KEYS.settings,
    () => unwrap(api.GET("/api/v1/report-cards/settings/parent-links")),
    { enabled },
  );
}

export function useBatchShare(batchId: string, enabled: boolean): Loadable<BatchShare> {
  const api = useBffClient("staff");
  return useApiQuery(
    SHARE_KEYS.batch(batchId),
    () =>
      unwrap(
        api.GET("/api/v1/report-card-batches/{batch_id}/parent-links", {
          params: { path: { batch_id: batchId } },
        }),
      ),
    { enabled },
  );
}

export function useCardShare(cardId: string, enabled: boolean): Loadable<CardShare> {
  const api = useBffClient("staff");
  return useApiQuery(
    SHARE_KEYS.card(cardId),
    () =>
      unwrap(
        api.GET("/api/v1/report-cards/{card_id}/parent-links", {
          params: { path: { card_id: cardId } },
        }),
      ),
    { enabled },
  );
}

export function saveLinkSettings(
  api: ApiClient,
  enabled: boolean,
  version: number,
): Promise<LinkSettings> {
  return unwrap(
    api.PUT("/api/v1/report-cards/settings/parent-links", {
      headers: { "If-Match": ifMatch(version) },
      body: { enabled },
    }),
  );
}

export function makeParentLink(
  api: ApiClient,
  cardId: string,
  guardianId: string,
): Promise<ParentLink> {
  return unwrap(
    api.POST("/api/v1/report-cards/{card_id}/parent-links", {
      params: { path: { card_id: cardId } },
      body: { guardian_id: guardianId },
    }),
  );
}

export function previewMessages(api: ApiClient, batchId: string): Promise<MessagesPreview> {
  return unwrap(
    api.POST("/api/v1/report-card-batches/{batch_id}/parent-messages/preview", {
      params: { path: { batch_id: batchId } },
    }),
  );
}

export function sendMessages(
  api: ApiClient,
  batchId: string,
  previewToken: string,
  idempotencyKey: string,
): Promise<MessagesSent> {
  return untilAnswered(() =>
    unwrap(
      api.POST("/api/v1/report-card-batches/{batch_id}/parent-messages", {
        params: { path: { batch_id: batchId } },
        headers: { "Idempotency-Key": idempotencyKey },
        body: { preview_token: previewToken },
      }),
    ),
  );
}
