import { Button, Modal } from "@bisheng/ui";
import { useContext, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { locationContext } from "@/contexts/locationContext";
import { userContext } from "@/contexts/userContext";
import type { PlatformReleaseNotice as Notice } from "@/controllers/API/platformReleaseNote";

export const platformReleaseNoticeKey = (notice: Notice, userId?: string | number | null) => {
  const scope = userId == null || userId === "" ? "anonymous" : String(userId);
  return `platform_release_notice_seen:${scope}:${notice.revision}:${notice.version}:${notice.published_at ?? ""}`;
};

const hasSeen = (key: string) => {
  if (!key) return false;
  try {
    return !!window.localStorage.getItem(key);
  } catch {
    return false;
  }
};

export function PlatformReleaseNotice() {
  const { t } = useTranslation();
  const { appConfig, reloadConfig } = useContext(locationContext);
  const { user } = useContext(userContext);
  const reloadRef = useRef(reloadConfig);
  reloadRef.current = reloadConfig;
  const notice = appConfig.platformReleaseNotice as Notice | null | undefined;
  const key = notice ? platformReleaseNoticeKey(notice, user?.user_id) : "";
  const [dismissedKey, setDismissedKey] = useState("");

  useEffect(() => {
    reloadRef.current?.();
  }, []);

  if (!notice || !key || dismissedKey === key || hasSeen(key)) return null;

  const close = () => {
    try {
      window.localStorage.setItem(key, "1");
    } catch {
      // ignore storage failures
    }
    setDismissedKey(key);
  };

  return (
    <Modal
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
      size="medium"
      title={notice.title.trim() || t("releaseNote.noticeTitle")}
      description={notice.version ? `v${notice.version}` : undefined}
      closeLabel={t("releaseNote.close")}
      footer={<Button onClick={close}>{t("releaseNote.gotIt")}</Button>}
    >
      <div className="whitespace-pre-wrap pb-2 text-body leading-6 text-text-1">{notice.content}</div>
    </Modal>
  );
}
