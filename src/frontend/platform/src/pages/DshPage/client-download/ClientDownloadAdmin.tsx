import { Button, Input, Select, toast } from "@bisheng/ui";
import { Outlined } from "bisheng-icons";
import { useCallback, useContext, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSelectLabels } from "@/components/bs-comp/formFields/useSelectLabels";
import { bsConfirm } from "@/components/bs-ui/alertDialog/useConfirm";
import { userContext } from "@/contexts/userContext";
import {
    type ClientPackageAdmin,
    type ClientPackageArch,
    type ClientPackagePlatform,
    deleteClientPackage,
    getAdminClientPackages,
    setClientPackagePublished,
    uploadClientPackage,
} from "@/controllers/API/clientPackages";
import { showApiError } from "@/controllers/request";

const PLATFORM_OPTIONS = [
    { value: "windows", label: "Windows" },
    { value: "macos", label: "macOS" },
];

// Only the builds that actually ship: macOS has Intel and Apple Silicon, Windows only x64.
const ARCH_OPTIONS: Record<ClientPackagePlatform, { value: ClientPackageArch; label: string }[]> = {
    windows: [{ value: "x64", label: "dsh.clientDownloadPage.archX64" }],
    macos: [
        { value: "x64", label: "dsh.clientDownloadPage.archX64" },
        { value: "arm64", label: "dsh.clientDownloadPage.archArm64" },
    ],
};

const ACCEPTED_FILES: Record<ClientPackagePlatform, string> = {
    windows: ".exe,.msi,.zip",
    macos: ".dmg,.pkg,.zip",
};

function formatSize(bytes: number): string {
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

// Backend timestamps are UTC without a zone suffix; append Z so the browser
// converts them to local time instead of treating them as local wall time.
function formatDateTime(value: string | null): string {
    if (!value) return "";
    const zoned = /(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : `${value}Z`;
    const date = new Date(zoned);
    return Number.isNaN(date.getTime()) ? "" : date.toLocaleString();
}

/** F029: upload, publish and retire G-WORK Desktop installers from /dsh. */
export function ClientDownloadAdmin() {
    const { t } = useTranslation();
    const selectLabels = useSelectLabels();
    const { user } = useContext(userContext);
    // Matches the access-settings panel: only a global administrator may edit.
    const canEdit = user?.role === "admin" || !!user?.is_global_super;
    const [rows, setRows] = useState<ClientPackageAdmin[] | null>(null);
    const [loadFailed, setLoadFailed] = useState(false);
    const [platform, setPlatform] = useState<ClientPackagePlatform>("windows");
    const [arch, setArch] = useState<ClientPackageArch>("x64");
    const [version, setVersion] = useState("");
    const [file, setFile] = useState<File | null>(null);
    const [busy, setBusy] = useState(false);
    const fileInput = useRef<HTMLInputElement>(null);

    const load = useCallback(async (signal?: AbortSignal) => {
        try {
            setRows(await getAdminClientPackages(signal));
            setLoadFailed(false);
        } catch {
            if (!signal?.aborted) setLoadFailed(true);
        }
    }, []);

    useEffect(() => {
        const controller = new AbortController();
        void load(controller.signal);
        return () => controller.abort();
    }, [load]);

    const handleUpload = async () => {
        if (!file || !version.trim() || busy) return;
        setBusy(true);
        try {
            await uploadClientPackage({ platform, arch, version: version.trim(), file });
            setVersion("");
            setFile(null);
            if (fileInput.current) fileInput.current.value = "";
            await load();
            toast.show({ type: "success", message: t("dsh.clientDownloadForm.uploaded") });
        } catch (cause) {
            showApiError(cause);
        } finally {
            setBusy(false);
        }
    };

    const handlePublished = async (row: ClientPackageAdmin, published: boolean) => {
        try {
            await setClientPackagePublished(row.id, published);
            await load();
        } catch (cause) {
            showApiError(cause);
        }
    };

    const handleDelete = (row: ClientPackageAdmin) => {
        bsConfirm({
            title: t("dsh.clientDownloadForm.delete"),
            desc: t("dsh.clientDownloadForm.deleteConfirm", { name: row.file_name }),
            okTxt: t("dsh.clientDownloadForm.delete"),
            canelTxt: t("dsh.clientDownloadForm.cancel"),
            onOk: async (close: () => void) => {
                try {
                    await deleteClientPackage(row.id);
                    close();
                    await load();
                } catch (cause) {
                    showApiError(cause);
                }
            },
        });
    };

    return (
        <div className="flex h-full min-h-0 flex-col gap-6 overflow-y-auto px-6 py-5">
            {canEdit && (
                <>
                    <section className="flex flex-wrap items-end gap-3">
                <label className="flex flex-col gap-1">
                    <span className="text-caption text-text-3">{t("dsh.clientDownloadForm.platform")}</span>
                    <Select
                        {...selectLabels}
                        aria-label={t("dsh.clientDownloadForm.platform")}
                        className="w-40"
                        value={platform}
                        options={PLATFORM_OPTIONS}
                        onChange={(value) => {
                            if (value === "windows" || value === "macos") {
                                setPlatform(value);
                                setArch("x64");
                                setFile(null);
                                if (fileInput.current) fileInput.current.value = "";
                            }
                        }}
                    />
                </label>
                <label className="flex flex-col gap-1">
                    <span className="text-caption text-text-3">{t("dsh.clientDownloadForm.arch")}</span>
                    <Select
                        {...selectLabels}
                        aria-label={t("dsh.clientDownloadForm.arch")}
                        className="w-48"
                        value={arch}
                        options={ARCH_OPTIONS[platform].map((option) => ({
                            value: option.value,
                            label: t(option.label),
                        }))}
                        onChange={(value) => {
                            if (value === "x64" || value === "arm64") setArch(value);
                        }}
                    />
                </label>
                <label className="flex flex-col gap-1">
                    <span className="text-caption text-text-3">{t("dsh.clientDownloadForm.version")}</span>
                    <Input
                        className="w-48"
                        value={version}
                        placeholder="3.1.0"
                        onChange={(event) => setVersion(event.target.value)}
                    />
                </label>
                <div className="flex flex-col gap-1">
                    <span className="text-caption text-text-3">{t("dsh.clientDownloadForm.file")}</span>
                    <div className="flex items-center gap-2">
                        <input
                            ref={fileInput}
                            type="file"
                            accept={ACCEPTED_FILES[platform]}
                            className="hidden"
                            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
                        />
                        <Button type="button" variant="outlined" onClick={() => fileInput.current?.click()}>
                            {t("dsh.clientDownloadForm.chooseFile")}
                        </Button>
                        <span className="max-w-64 truncate text-body-sm text-text-2">
                            {file?.name ?? t("dsh.clientDownloadForm.noFile")}
                        </span>
                    </div>
                </div>
                <Button type="button" loading={busy} disabled={!file || !version.trim()} onClick={() => void handleUpload()}>
                    {t("dsh.clientDownloadForm.upload")}
                </Button>
            </section>
            <p className="text-caption text-text-3">
                {t("dsh.clientDownloadForm.allowedHint", {
                    types: ACCEPTED_FILES[platform],
                    limit: "1024 MiB",
                })}
            </p>
                </>
            )}

            <section className="flex min-h-0 flex-col gap-2">
                {loadFailed ? (
                    <p role="alert" className="text-body-sm text-text-2">
                        {t("dsh.clientDownloadForm.loadFailed")}{" "}
                        <Button variant="link" onClick={() => void load()}>
                            {t("dsh.clientDownloadForm.retry")}
                        </Button>
                    </p>
                ) : !rows ? (
                    <p role="status" className="text-body-sm text-text-2">
                        {t("dsh.clientDownloadForm.loading")}
                    </p>
                ) : rows.length === 0 ? (
                    <p className="text-body-sm text-text-2">{t("dsh.clientDownloadForm.empty")}</p>
                ) : (
                    <table className="w-full text-left text-body-sm">
                        <thead>
                            <tr className="text-caption text-text-3">
                                <th className="py-2 pr-4 font-normal">{t("dsh.clientDownloadForm.file")}</th>
                                <th className="py-2 pr-4 font-normal">{t("dsh.clientDownloadForm.platform")}</th>
                                <th className="py-2 pr-4 font-normal">{t("dsh.clientDownloadForm.arch")}</th>
                                <th className="py-2 pr-4 font-normal">{t("dsh.clientDownloadForm.version")}</th>
                                <th className="py-2 pr-4 font-normal">{t("dsh.clientDownloadForm.size")}</th>
                                <th className="py-2 pr-4 font-normal">{t("dsh.clientDownloadForm.uploadedAt")}</th>
                                <th className="py-2 pr-4 font-normal">{t("dsh.clientDownloadForm.status")}</th>
                                {canEdit && <th className="py-2 font-normal">{t("dsh.clientDownloadForm.actions")}</th>}
                            </tr>
                        </thead>
                        <tbody>
                            {rows.map((row) => (
                                <tr key={row.id} className="border-t border-border-base text-text-1">
                                    <td className="max-w-80 truncate py-2 pr-4">{row.file_name}</td>
                                    <td className="py-2 pr-4">{row.platform === "windows" ? "Windows" : "macOS"}</td>
                                    <td className="py-2 pr-4">
                                        {t(
                                            row.arch === "arm64"
                                                ? "dsh.clientDownloadPage.archArm64"
                                                : "dsh.clientDownloadPage.archX64",
                                        )}
                                    </td>
                                    <td className="py-2 pr-4">{row.version}</td>
                                    <td className="py-2 pr-4">{formatSize(row.size)}</td>
                                    <td className="py-2 pr-4">{formatDateTime(row.created_at)}</td>
                                    <td className="py-2 pr-4">
                                        {row.published
                                            ? t("dsh.clientDownloadForm.published")
                                            : t("dsh.clientDownloadForm.unpublished")}
                                    </td>
                                    {canEdit && (
                                        <td className="flex gap-2 py-2">
                                            <Button
                                                variant="text"
                                                onClick={() => void handlePublished(row, !row.published)}
                                            >
                                                {row.published
                                                    ? t("dsh.clientDownloadForm.unpublish")
                                                    : t("dsh.clientDownloadForm.publish")}
                                            </Button>
                                            <Button variant="text" onClick={() => handleDelete(row)}>
                                                <Outlined.Delete className="mr-1 size-4" />
                                                {t("dsh.clientDownloadForm.delete")}
                                            </Button>
                                        </td>
                                    )}
                                </tr>
                            ))}
                        </tbody>
                    </table>
                )}
            </section>
        </div>
    );
}
