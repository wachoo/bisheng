import { Outlined } from "bisheng-icons";
import { RefreshCw } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

interface ClientDownloadPreviewPanelProps {
    downloadUrl: string | null;
}

/** Mirrors the appearance-settings preview aside, rendering the full configured download page. */
export function ClientDownloadPreviewPanel({ downloadUrl }: ClientDownloadPreviewPanelProps) {
    const { t } = useTranslation();
    const [reloadKey, setReloadKey] = useState(0);
    const url = downloadUrl?.trim() || null;

    return (
        <aside
            aria-label={t("dsh.clientDownloadPreview.title")}
            className="h-fit space-y-4 rounded-md border border-border-base bg-background p-4 xl:sticky xl:top-5"
        >
            <div className="flex min-h-6 items-center justify-between gap-3">
                <h3 className="text-base font-medium text-text-1">
                    <button
                        type="button"
                        onClick={() => setReloadKey((value) => value + 1)}
                        disabled={!url}
                        title={url ? t("dsh.clientDownloadPreview.refresh") : undefined}
                        className="flex items-center gap-1.5 rounded transition-colors hover:text-primary disabled:cursor-default disabled:text-text-1"
                    >
                        {t("dsh.clientDownloadPreview.title")}
                        {url && <RefreshCw className="size-3.5" aria-hidden="true" />}
                    </button>
                </h3>
                {url ? (
                    <a
                        href={url}
                        target="_blank"
                        rel="noopener noreferrer"
                        title={url}
                        className="truncate rounded bg-primary/10 px-2 py-1 text-xs text-primary hover:underline"
                    >
                        {t("dsh.clientDownloadPreview.openPage")}
                    </a>
                ) : (
                    <span className="truncate rounded bg-primary/10 px-2 py-1 text-xs text-primary">
                        {t("dsh.clientDownloadPreview.openPage")}
                    </span>
                )}
            </div>
            {url ? (
                <div className="overflow-hidden rounded-md border border-border-base bg-background shadow-sm">
                    <div className="flex h-10 items-center gap-2 border-b border-border-base bg-muted px-3">
                        <span className="size-2 rounded-full bg-border" />
                        <span className="size-2 rounded-full bg-border" />
                        <span className="size-2 rounded-full bg-border" />
                        <span
                            title={url}
                            className="min-w-0 flex-1 truncate rounded bg-background px-3 py-1 text-xs text-text-2"
                        >
                            {url}
                        </span>
                    </div>
                    <iframe
                        key={`${url}-${reloadKey}`}
                        title={t("dsh.clientDownloadPreview.title")}
                        src={url}
                        className="block h-[520px] w-full border-0 bg-background"
                        loading="lazy"
                        sandbox="allow-same-origin allow-scripts allow-forms allow-popups allow-downloads"
                    />
                </div>
            ) : (
                <div className="flex min-h-[220px] items-center justify-center rounded-md border border-dashed border-border-base bg-muted/30 p-6">
                    <div className="space-y-3 text-center">
                        <div className="mx-auto flex size-12 items-center justify-center rounded-md bg-background text-text-2 shadow-sm">
                            <Outlined.DeviceDesktopExchange className="size-6" aria-hidden="true" />
                        </div>
                        <p className="text-sm text-text-3">{t("dsh.clientDownloadPreview.empty")}</p>
                    </div>
                </div>
            )}
        </aside>
    );
}
