import type { PlatformReleaseNotice } from "~/@types/chat";

export function platformReleaseNoticeKey(notice: PlatformReleaseNotice): string {
  return `platform_release_notice_seen:${notice.revision}:${notice.version}:${notice.published_at ?? ""}`;
}

export function isPlatformReleaseNoticeSeen(key: string): boolean {
  if (!key) return false;
  try {
    return !!window.localStorage.getItem(key);
  } catch {
    return false;
  }
}

export function markPlatformReleaseNoticeSeen(key: string): void {
  if (!key) return;
  try {
    window.localStorage.setItem(key, "1");
  } catch {
    // ignore storage failures
  }
}
