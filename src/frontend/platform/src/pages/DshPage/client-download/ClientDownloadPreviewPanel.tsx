import { Button } from "@bisheng/ui";
import { Outlined } from "bisheng-icons";
import { useTranslation } from "react-i18next";

interface ClientDownloadPreviewPanelProps {
    downloadUrl: string | null;
}

/** Mirrors the appearance-settings preview aside, linking to the configured download page. */
export function ClientDownloadPreviewPanel({ downloadUrl }: ClientDownloadPreviewPanelProps) {
    const { t } = useTranslation();
    const url = downloadUrl?.trim() || null;

    return (
        <aside
            aria-label={t("dsh.clientDownloadPreview.title")}
            className="h-fit space-y-4 rounded-md border border-border-base bg-background p-4 xl:sticky xl:top-5"
        >
            <div className="flex min-h-6 items-center justify-between gap-3">
                <h3 className="text-base font-medium text-text-1">{t("dsh.clientDownloadPreview.title")}</h3>
                <span className="truncate rounded bg-primary/10 px-2 py-1 text-xs text-primary">
                    {t("dsh.downloadAddress")}
                </span>
            </div>
            {url ? (
                <div className="overflow-hidden rounded-md border border-border-base bg-background shadow-sm">
                    <div className="flex h-10 items-center gap-2 border-b border-border-base bg-muted px-3">
                        <span className="size-2 rounded-full bg-border" />
                        <span className="size-2 rounded-full bg-border" />
                        <span className="size-2 rounded-full bg-border" />
                        <a
                            href={url}
                            target="_blank"
                            rel="noopener noreferrer"
                            title={url}
                            className="min-w-0 flex-1 truncate rounded bg-background px-3 py-1 text-xs text-primary hover:underline"
                        >
                            {url}
                        </a>
                    </div>
                    <div className="flex min-h-[220px] flex-col items-center justify-center gap-3 bg-background p-6 text-center">
                        <div className="flex size-12 items-center justify-center rounded-md bg-muted/60 text-text-2">
                            <Outlined.DeviceDesktopExchange className="size-6" aria-hidden="true" />
                        </div>
                        <p className="text-sm text-text-2">{t("dsh.clientDownloadPreview.hint")}</p>
                        <Button asChild variant="solid">
                            <a href={url} target="_blank" rel="noopener noreferrer">
                                <Outlined.Eye className="mr-1.5 size-4" aria-hidden="true" />
                                {t("dsh.clientDownloadPreview.open")}
                            </a>
                        </Button>
                    </div>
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
