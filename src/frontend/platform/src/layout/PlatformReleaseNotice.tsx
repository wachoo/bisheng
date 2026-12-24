import { Button, Modal } from "@bisheng/ui";
import { useContext, useState } from "react";
import { useTranslation } from "react-i18next";
import { locationContext } from "@/contexts/locationContext";
import type { PlatformReleaseNotice as Notice } from "@/controllers/API/platformReleaseNote";

export const platformReleaseNoticeKey = (notice: Notice) =>
  `platform_release_notice_seen:${notice.revision}:${notice.version}:${notice.published_at ?? ""}`;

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
  const { appConfig } = useContext(locationContext);
  const notice = appConfig.platformReleaseNotice as Notice | null | undefined;
  const key = notice ? platformReleaseNoticeKey(notice) : "";
  const [dismissedKey, setDismissedKey] = useState("");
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
