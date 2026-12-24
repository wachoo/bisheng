import { Badge } from "@bisheng/ui";
import { Outlined } from "bisheng-icons";
import type { PlatformReleaseNotice } from "~/@types/chat";
import useLocalize from "~/hooks/useLocalize";
import { cn } from "~/utils";

export interface ReleaseNoticeNotificationRowProps {
  notice: PlatformReleaseNotice;
  formatTime: (value: string) => string;
  unread: boolean;
  onOpen: () => void;
}

export function ReleaseNoticeNotificationRow({
  notice,
  formatTime,
  unread,
  onOpen,
}: ReleaseNoticeNotificationRowProps) {
  const localize = useLocalize();
  const title = (notice.title ?? "").trim() || localize("com_platform_release_notice.title");
  const textColor = unread ? "text-text-1" : "text-[#989898]";

  return (
    <button
      type="button"
      data-release-version={notice.version}
      onClick={onOpen}
      className="flex w-full cursor-pointer flex-col gap-2 rounded-xl p-3 text-left transition-colors duration-300 hover:bg-fill-1"
    >
      <div className="flex items-start gap-2">
        <span className="flex size-6 shrink-0 items-center justify-center rounded-full bg-fill-2 text-text-2">
          <Outlined.Bell aria-hidden="true" className="size-4" />
        </span>
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <div className={cn("flex min-w-0 flex-row flex-wrap gap-1 text-[14px] leading-6", textColor)}>
            <span className="min-w-0 font-medium">{title}</span>
            {notice.version ? <span className="shrink-0 text-[12px] text-text-3">v{notice.version}</span> : null}
          </div>
          <div className={cn("line-clamp-2 whitespace-pre-wrap text-[13px] leading-6", unread ? "text-text-2" : "text-[#989898]")}>
            {notice.content}
          </div>
          {notice.published_at ? (
            <span className="text-[12px] tabular-nums text-text-3">{formatTime(notice.published_at)}</span>
          ) : null}
        </div>
        {unread && <Badge dot className="mt-2 shrink-0" />}
      </div>
    </button>
  );
}
