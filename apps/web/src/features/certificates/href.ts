import type { CertificateFilters } from "./filters";

/**
 * The list with these filters: `/certificates?status=…` (codes and ids only). Apart from
 * `filters.ts`, whose checks bring zod: the browser needs only this.
 */
export function certificatesHref(filters: CertificateFilters): string {
  const params = new URLSearchParams();
  if (filters.certificateType) params.set("certificate_type", filters.certificateType);
  if (filters.status) params.set("status", filters.status);
  if (filters.studentId) params.set("student_id", filters.studentId);
  const search = params.toString();
  return search ? `/certificates?${search}` : "/certificates";
}
