import { API_BASE_URL } from "@/lib/api";
import type { Citation } from "@/lib/types";

/** Open a cited filing PDF at the cited page in a new tab. */
export function openFiling(c: Pick<Citation, "doc_id" | "page">): void {
  if (!c.doc_id) return;
  const page = c.page ? `#page=${c.page}` : "";
  window.open(
    `${API_BASE_URL}/api/v1/filings/documents/${c.doc_id}/file${page}`,
    "_blank",
    "noopener",
  );
}
