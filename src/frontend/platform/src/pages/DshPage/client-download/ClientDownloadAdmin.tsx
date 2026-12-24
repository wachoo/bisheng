import { Button, Input, Select, Switch, Textarea, toast } from "@bisheng/ui";
import { Outlined } from "bisheng-icons";
import { type DragEvent, useCallback, useContext, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { useSelectLabels } from "@/components/bs-comp/formFields/useSelectLabels";
import { bsConfirm } from "@/components/bs-ui/alertDialog/useConfirm";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/bs-ui/dialog";
import { userContext } from "@/contexts/userContext";
import {
    type ClientPackageAdmin,
    type ClientPackageArch,
    type ClientPackagePlatform,
    deleteClientPackage,
    getAdminClientPackages,
    setClientPackagePublished,
    updateClientPackage,
} from "@/controllers/API/clientPackages";
import { showApiError } from "@/controllers/request";
import { useClientPackageUploads } from "@/store/clientPackageUploads";
import { ClientDownloadPreviewPanel } from "./ClientDownloadPreviewPanel";
import { startClientPackageUpload } from "./clientPackageUpload";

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
const MAX_UPLOAD_BYTES = 1024 * 1024 * 1024;
const MAX_UPLOAD_LABEL = "1024 MiB";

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

interface ClientDownloadAdminProps {
    downloadUrl?: string | null;
}

/** F029: upload, publish and retire G-WORK Desktop installers from /dsh. */
export function ClientDownloadAdmin({ downloadUrl = null }: ClientDownloadAdminProps = {}) {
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
    const [dragActive, setDragActive] = useState(false);
    const [publishingId, setPublishingId] = useState<string | null>(null);
    const [editingRow, setEditingRow] = useState<ClientPackageAdmin | null>(null);
    const [editPlatform, setEditPlatform] = useState<ClientPackagePlatform>("windows");
    const [editArch, setEditArch] = useState<ClientPackageArch>("x64");
    const [editVersion, setEditVersion] = useState("");
    const [editChangelog, setEditChangelog] = useState("");
    const [savingEdit, setSavingEdit] = useState(false);
    const fileInput = useRef<HTMLInputElement>(null);
    const uploadRevision = useClientPackageUploads((state) => state.revision);
    const previewDownloadUrl = downloadUrl?.trim() || null;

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
    }, [load, uploadRevision]);

    const selectFile = (nextFile: File | null) => {
        if (!nextFile) {
            setFile(null);
            return;
        }
        const accepted = ACCEPTED_FILES[platform].split(",");
        const validExtension = accepted.some((ext) => nextFile.name.toLowerCase().endsWith(ext));
        if (!validExtension || nextFile.size <= 0 || nextFile.size > MAX_UPLOAD_BYTES) {
            toast.show({
                type: "error",
                message: t("dsh.clientDownloadForm.allowedHint", {
                    types: ACCEPTED_FILES[platform],
                    limit: MAX_UPLOAD_LABEL,
                }),
            });
            if (fileInput.current) fileInput.current.value = "";
            return;
        }
        if (platform === "macos") {
            const buildArch = nextFile.name.toLowerCase().match(/^g-work-mac-(arm64|x64)[.-]/)?.[1];
            if (buildArch === "arm64" || buildArch === "x64") setArch(buildArch);
        }
        setFile(nextFile);
    };

    const handleDrop = (event: DragEvent<HTMLButtonElement>) => {
        event.preventDefault();
        setDragActive(false);
        selectFile(event.dataTransfer.files?.[0] ?? null);
    };

    const handleUpload = () => {
        if (!file || !version.trim()) return;
        startClientPackageUpload({ platform, arch, version: version.trim(), file });
        setVersion("");
        setFile(null);
        setDragActive(false);
        if (fileInput.current) fileInput.current.value = "";
    };

    const handlePublished = async (row: ClientPackageAdmin, published: boolean) => {
        if (publishingId !== null) return;
        setPublishingId(row.id);
        try {
            await setClientPackagePublished(row.id, published);
            await load();
        } catch (cause) {
            showApiError(cause);
        } finally {
            setPublishingId(null);
        }
    };

    const openEdit = (row: ClientPackageAdmin) => {
        setEditingRow(row);
        setEditPlatform(row.platform);
        setEditArch(row.arch);
        setEditVersion(row.version);
        setEditChangelog(row.changelog ?? "");
    };

    const handleEdit = async () => {
        if (!editingRow || !editVersion.trim() || savingEdit) return;
        setSavingEdit(true);
        try {
            await updateClientPackage(editingRow.id, {
                platform: editPlatform,
                arch: editArch,
                version: editVersion.trim(),
                changelog: editChangelog,
            });
            setEditingRow(null);
            toast.show({ type: "success", message: t("dsh.clientDownloadForm.edited") });
            await load();
        } catch (cause) {
            showApiError(cause);
        } finally {
            setSavingEdit(false);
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
        <div className="h-full min-h-0 overflow-y-auto px-6 py-5">
            <div className="mx-auto grid max-w-[1480px] grid-cols-1 gap-6 xl:grid-cols-[minmax(0,1fr)_520px]">
                <div className="flex min-w-0 flex-col gap-6">
            {canEdit && (
                <section className="flex flex-col gap-3">
                    <div className="flex flex-wrap items-end gap-3">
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
                        <Button type="button" disabled={!file || !version.trim()} onClick={handleUpload}>
                            {t("dsh.clientDownloadForm.upload")}
                        </Button>
                    </div>
                    <div className="flex flex-col gap-1">
                        <span className="text-caption text-text-3">{t("dsh.clientDownloadForm.file")}</span>
                        <input
                            ref={fileInput}
                            type="file"
                            accept={ACCEPTED_FILES[platform]}
                            className="hidden"
                            onChange={(event) => selectFile(event.target.files?.[0] ?? null)}
                        />
                        <button
                            type="button"
                            onClick={() => fileInput.current?.click()}
                            onDragEnter={(event) => {
                                event.preventDefault();
                                setDragActive(true);
                            }}
                            onDragOver={(event) => {
                                event.preventDefault();
                                setDragActive(true);
                            }}
                            onDragLeave={() => setDragActive(false)}
                            onDrop={handleDrop}
                            className={`flex w-full items-center gap-3 rounded-xl border border-dashed px-4 py-3 text-left transition-colors ${
                                dragActive
                                    ? "border-primary bg-primary/5"
                                    : "border-border-base hover:border-primary"
                            }`}
                        >
                            <Outlined.Upload className="size-5 shrink-0 text-text-2" aria-hidden="true" />
                            <span className="min-w-0 flex-1 truncate text-body text-text-1">
                                {dragActive
                                    ? t("dsh.clientDownloadForm.dropActive")
                                    : file?.name ?? t("dsh.clientDownloadForm.dropHere")}
                            </span>
                            <span className="shrink-0 text-caption text-text-3">
                                {t("dsh.clientDownloadForm.chooseFile")}
                            </span>
                        </button>
                    </div>
                    <p className="text-caption text-text-3">
                        {t("dsh.clientDownloadForm.allowedHint", {
                            types: ACCEPTED_FILES[platform],
                            limit: MAX_UPLOAD_LABEL,
                        })}
                    </p>
                </section>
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
                                <th className="py-2 pr-4 font-normal">{t("dsh.clientDownloadForm.publish")}</th>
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
                                        <div className="flex flex-col items-start gap-1">
                                            <Switch
                                                size="small"
                                                checked={row.published}
                                                loading={canEdit && publishingId === row.id}
                                                disabled={
                                                    !canEdit ||
                                                    row.has_published_conflict ||
                                                    (publishingId !== null && publishingId !== row.id)
                                                }
                                                aria-label={
                                                    row.published
                                                        ? t("dsh.clientDownloadForm.unpublish")
                                                        : t("dsh.clientDownloadForm.publish")
                                                }
                                                onCheckedChange={(checked) => {
                                                    void handlePublished(row, checked);
                                                }}
                                            />
                                            {row.has_published_conflict && (
                                                <span className="text-caption text-danger">
                                                    {t("dsh.clientDownloadForm.versionConflictHint")}
                                                </span>
                                            )}
                                        </div>
                                    </td>
                                    {canEdit && (
                                        <td className="py-2">
                                            <div className="flex items-center gap-1">
                                                <Button
                                                    type="button"
                                                    variant="text"
                                                    size="small"
                                                    color="default"
                                                    iconOnly
                                                    aria-label={t("dsh.clientDownloadForm.edit")}
                                                    title={t("dsh.clientDownloadForm.edit")}
                                                    onClick={() => openEdit(row)}
                                                >
                                                    <Outlined.Edit className="size-4" aria-hidden="true" />
                                                </Button>
                                                <Button
                                                    type="button"
                                                    variant="text"
                                                    size="small"
                                                    color="default"
                                                    iconOnly
                                                    aria-label={t("dsh.clientDownloadForm.delete")}
                                                    title={t("dsh.clientDownloadForm.delete")}
                                                    onClick={() => handleDelete(row)}
                                                >
                                                    <Outlined.Delete className="size-4" aria-hidden="true" />
                                                </Button>
                                            </div>
                                        </td>
                                    )}
                                </tr>
                            ))}
                        </tbody>
                    </table>
                )}
            </section>
                </div>
                <ClientDownloadPreviewPanel downloadUrl={previewDownloadUrl} />
            </div>
            <Dialog
                open={editingRow !== null}
                onOpenChange={(open) => {
                    if (!open && !savingEdit) setEditingRow(null);
                }}
            >
                <DialogContent className="sm:max-w-[560px]">
                    <DialogHeader>
                        <DialogTitle>{t("dsh.clientDownloadForm.editTitle")}</DialogTitle>
                        <DialogDescription>{editingRow?.file_name}</DialogDescription>
                    </DialogHeader>
                    <div className="flex flex-col gap-4">
                        <label className="flex flex-col gap-1">
                            <span className="text-caption text-text-3">{t("dsh.clientDownloadForm.platform")}</span>
                            <Select
                                {...selectLabels}
                                aria-label={t("dsh.clientDownloadForm.platform")}
                                className="w-full"
                                value={editPlatform}
                                options={PLATFORM_OPTIONS}
                                onChange={(value) => {
                                    if (value === "windows" || value === "macos") {
                                        setEditPlatform(value);
                                        if (!ARCH_OPTIONS[value].some((option) => option.value === editArch)) {
                                            setEditArch("x64");
                                        }
                                    }
                                }}
                            />
                        </label>
                        <label className="flex flex-col gap-1">
                            <span className="text-caption text-text-3">{t("dsh.clientDownloadForm.arch")}</span>
                            <Select
                                {...selectLabels}
                                aria-label={t("dsh.clientDownloadForm.arch")}
                                className="w-full"
                                value={editArch}
                                options={ARCH_OPTIONS[editPlatform].map((option) => ({
                                    value: option.value,
                                    label: t(option.label),
                                }))}
                                onChange={(value) => {
                                    if (value === "x64" || value === "arm64") setEditArch(value);
                                }}
                            />
                        </label>
                        <label className="flex flex-col gap-1">
                            <span className="text-caption text-text-3">{t("dsh.clientDownloadForm.version")}</span>
                            <Input
                                aria-label={t("dsh.clientDownloadForm.version")}
                                value={editVersion}
                                placeholder="3.1.0"
                                onChange={(event) => setEditVersion(event.target.value)}
                            />
                        </label>
                        <label className="flex flex-col gap-1">
                            <span className="text-caption text-text-3">{t("dsh.clientDownloadForm.changelog")}</span>
                            <Textarea
                                aria-label={t("dsh.clientDownloadForm.changelog")}
                                className="w-full"
                                rows={6}
                                maxLength={20000}
                                showCount
                                value={editChangelog}
                                placeholder={t("dsh.clientDownloadForm.changelogPlaceholder")}
                                onChange={(event) => setEditChangelog(event.target.value)}
                            />
                        </label>
                    </div>
                    <DialogFooter>
                        <Button
                            type="button"
                            variant="outlined"
                            color="default"
                            disabled={savingEdit}
                            onClick={() => setEditingRow(null)}
                        >
                            {t("dsh.clientDownloadForm.cancel")}
                        </Button>
                        <Button
                            type="button"
                            loading={savingEdit}
                            disabled={!editVersion.trim()}
                            onClick={() => void handleEdit()}
                        >
                            {t("dsh.clientDownloadForm.save")}
                        </Button>
                    </DialogFooter>
                </DialogContent>
            </Dialog>
        </div>
    );
}
