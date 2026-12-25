import type { EntryHealth } from "@/controllers/API/companyMonitoring";

export function healthResponse({ http_status: code, evidence_type }: EntryHealth, t: (key: string) => string) {
  if (!code) return "";
  const label = "HTTP " + code;
  if (evidence_type !== "site") return label;
  let note = "";
  if (code === 401 || code === 403) note = t("http.auth");
  else if (code === 404) note = t("http.notFound");
  else if (code === 405 || code === 501) note = t("http.method");
  else if (code >= 300 && code < 400) note = t("http.redirect");
  else if (code >= 500 && code < 600) note = t("http.server");
  return note ? label + " · " + note : label;
}
