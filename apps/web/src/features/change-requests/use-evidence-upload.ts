"use client";

import { useCallback, useRef } from "react";
import type { ApiClient } from "@schoolos/api-client";
import { existingDocumentId } from "@/lib/api-errors";
import { ApiError, newIdempotencyKey } from "@/lib/bff/query";
import { StorageUploadError, uploadEvidence, type UploadKeys, type UploadStep } from "./upload";

interface Kept {
  file: string;
  keys: UploadKeys;
  documentId: string | null;
}

/**
 * Uploads a signed form at most once per screen visit. The consent form lists every purpose on
 * one sheet, so the same scan backs several answers: the second upload was refused as a
 * duplicate. Another file starts with new keys (a key sent with other values is refused), the
 * same file tried again after a lost answer keeps its keys, and a file SchoolOS already has (409
 * `duplicate_document`, named only when this person can open it) is used as it is. `forget` is
 * for an answer refused because of its form (the virus check failed meanwhile): the next try
 * uploads the file again instead of sending the same unusable document for ever.
 */
export function useEvidenceUpload(api: ApiClient) {
  const kept = useRef<Kept | null>(null);
  const upload = useCallback(
    async (file: File, title: string, onStep: (step: UploadStep) => void): Promise<string> => {
      const id = `${file.name}:${file.size}:${file.lastModified}`;
      const fresh = (): Kept => ({
        file: id,
        keys: { upload: newIdempotencyKey(), register: newIdempotencyKey() },
        documentId: null,
      });
      const now = kept.current?.file === id ? kept.current : fresh();
      kept.current = now;
      if (now.documentId) return now.documentId;
      try {
        now.documentId = await uploadEvidence(api, file, title, now.keys, onStep);
        return now.documentId;
      } catch (failure) {
        const existing = existingDocumentId(failure);
        if (existing) {
          now.documentId = existing;
          return existing;
        }
        const spent =
          failure instanceof StorageUploadError ||
          (failure instanceof ApiError &&
            failure.status < 500 &&
            failure.code !== "idempotency_in_progress");
        if (spent) kept.current = null;
        throw failure;
      }
    },
    [api],
  );
  const forget = useCallback(() => {
    kept.current = null;
  }, []);
  return { upload, forget };
}
