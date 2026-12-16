import { Button } from "@bisheng/ui";
import { Outlined } from "bisheng-icons";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import {
    type ClientPackageArch,
    type ClientPackagePlatform,
    type ClientPackagePublic,
    getPublishedClientPackages,
} from "@/controllers/API/clientPackages";

const PLATFORM_ORDER: ClientPackagePlatform[] = ["windows", "macos"];
const PLATFORM_LABELS: Record<ClientPackagePlatform, string> = {
    windows: "Windows",
    macos: "macOS",
};
// macOS ships Intel and Apple Silicon builds; the row has to say which one it is.
const ARCH_LABELS: Record<ClientPackageArch, string> = {
    x64: "dsh.clientDownloadPage.archX64",
    arm64: "dsh.clientDownloadPage.archArm64",
};

function formatSize(bytes: number): string {
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

function formatDate(value: string | null): string {
    if (!value) return "";
    const date = new Date(`${value}Z`);
    return Number.isNaN(date.getTime()) ? "" : date.toLocaleDateString();
}

/** F029: the public, login-free G-WORK Desktop download page at /zh/enterprise/. */
export function ClientDownloadPage() {
    const { t } = useTranslation();
    const [rows, setRows] = useState<ClientPackagePublic[] | null>(null);
    const [failed, setFailed] = useState(false);

    useEffect(() => {
        const controller = new AbortController();
        getPublishedClientPackages(controller.signal)
            .then((data) => {
                if (!controller.signal.aborted) setRows(data);
            })
            .catch(() => {
                if (!controller.signal.aborted) setFailed(true);
            });
        return () => controller.abort();
    }, []);

    useEffect(() => {
        const previousTitle = document.title;
        const baseUrl = (typeof __APP_ENV__ !== "undefined" && __APP_ENV__?.BASE_URL) || "";
        const iconHref = `${baseUrl}/api/v1/brand/favicon`;
        const existingIcon = document.querySelector<HTMLLinkElement>("link[rel~='icon']");
        const previousIcon = existingIcon?.getAttribute("href") ?? null;
        const icon = existingIcon ?? document.createElement("link");
        if (!existingIcon) {
            icon.rel = "icon";
            document.head.appendChild(icon);
        }
        icon.href = iconHref;
        document.title = "G-WORK Desktop";
        return () => {
            document.title = previousTitle;
            if (existingIcon) {
                if (previousIcon) existingIcon.href = previousIcon;
                else existingIcon.remove();
            } else {
                icon.remove();
            }
        };
    }, []);

    const groups = PLATFORM_ORDER.map((platform) => ({
        platform,
        items: (rows ?? []).filter((row) => row.platform === platform),
    })).filter((group) => group.items.length > 0);

    return (
        <div className="min-h-screen bg-background-main px-6 py-12 text-text-1">
            <div className="mx-auto flex w-full max-w-3xl flex-col gap-8">
                <header className="flex flex-col gap-3">
                    <div className="flex items-center gap-3">
                        <span className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
                            <Outlined.DeviceDesktopExchange className="size-6" aria-hidden="true" />
                        </span>
                        <h1 className="text-[28px] font-semibold leading-tight">G-WORK Desktop</h1>
                    </div>
                    <p className="text-body text-text-2">{t("dsh.clientDownloadPage.subtitle")}</p>
                </header>

                {failed ? (
                    <p role="alert" className="text-body text-text-2">
                        {t("dsh.clientDownloadPage.loadFailed")}
                    </p>
                ) : !rows ? (
                    <p role="status" className="text-body text-text-2">
                        {t("dsh.clientDownloadPage.loading")}
                    </p>
                ) : groups.length === 0 ? (
                    <p className="rounded-xl border border-border-base bg-background-main-content px-6 py-10 text-center text-body text-text-2">
                        {t("dsh.clientDownloadPage.empty")}
                    </p>
                ) : (
                    groups.map(({ platform, items }) => (
                        <section
                            key={platform}
                            className="flex flex-col gap-4 rounded-xl border border-border-base bg-background-main-content p-6"
                        >
                            <div className="flex flex-wrap items-baseline justify-between gap-2">
                                <h2 className="text-[18px] font-semibold">{PLATFORM_LABELS[platform]}</h2>
                                <span className="text-caption text-text-3">
                                    {t("dsh.clientDownloadPage.latestVersion", { version: items[0].version })}
                                </span>
                            </div>
                            <ul className="flex flex-col divide-y divide-border-base">
                                {items.map((row) => (
                                    <li key={row.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                                        <div className="flex min-w-0 flex-col gap-1">
                                            <span className="truncate text-body font-medium">
                                                {t("dsh.clientDownloadPage.version", { version: row.version })}
                                            </span>
                                            <span className="text-caption text-text-3">
                                                {t(ARCH_LABELS[row.arch])} · {formatSize(row.size)}
                                                {row.published_at ? ` · ${formatDate(row.published_at)}` : ""}
                                            </span>
                                            {row.changelog && (
                                                <div className="mt-1 flex flex-col gap-1">
                                                    <span className="text-caption font-medium text-text-2">
                                                        {t("dsh.clientDownloadPage.changelog")}
                                                    </span>
                                                    <p className="whitespace-pre-line break-words text-caption leading-relaxed text-text-2">
                                                        {row.changelog}
                                                    </p>
                                                </div>
                                            )}
                                        </div>
                                        {row.download_url && (
                                            <Button asChild variant="solid">
                                                <a href={row.download_url} download>
                                                    <Outlined.Download className="mr-1.5 size-4" aria-hidden="true" />
                                                    {t("dsh.clientDownloadPage.download")}
                                                </a>
                                            </Button>
                                        )}
                                    </li>
                                ))}
                            </ul>
                        </section>
                    ))
                )}

                <footer className="text-caption text-text-3">{t("dsh.clientDownloadPage.footer")}</footer>
            </div>
        </div>
    );
}
