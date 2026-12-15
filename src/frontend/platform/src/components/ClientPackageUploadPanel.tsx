import { Button } from "@bisheng/ui";
import { Outlined } from "bisheng-icons";
import { useTranslation } from "react-i18next";
import { Progress } from "@/components/bs-ui/progress";
import {
    type ClientPackageUploadStatus,
    useClientPackageUploads,
} from "@/store/clientPackageUploads";

const STATUS_KEYS: Record<Exclude<ClientPackageUploadStatus, "uploading">, string> = {
    processing: "dsh.clientDownloadForm.processing",
    success: "dsh.clientDownloadForm.uploaded",
    error: "dsh.clientDownloadForm.uploadFailed",
};

/** Global background-upload indicator, mounted in the admin layout. */
export function ClientPackageUploadPanel() {
    const { t } = useTranslation();
    const tasks = useClientPackageUploads((state) => state.tasks);
    const clearFinished = useClientPackageUploads((state) => state.clearFinished);

    if (tasks.length === 0) return null;
    const hasFinished = tasks.some((task) => task.status === "success" || task.status === "error");

    return (
        <aside
            aria-label={t("dsh.clientDownloadForm.uploadTasks")}
            className="fixed bottom-6 right-6 z-popover flex w-[360px] max-w-[calc(100vw-3rem)] flex-col gap-2 rounded-xl border border-border-base bg-background-main-content p-3 shadow-popup"
        >
            <header className="flex items-center justify-between gap-2">
                <h2 className="flex items-center gap-2 text-body font-medium text-text-1">
                    <Outlined.Upload className="size-4 text-text-2" aria-hidden="true" />
                    {t("dsh.clientDownloadForm.uploadTasks")}
                </h2>
                {hasFinished && (
                    <Button variant="text" color="default" onClick={clearFinished}>
                        {t("dsh.clientDownloadForm.clearFinished")}
                    </Button>
                )}
            </header>
            <ul className="flex max-h-72 flex-col gap-3 overflow-y-auto">
                {tasks.map((task) => {
                    const active = task.status === "uploading" || task.status === "processing";
                    return (
                        <li key={task.id} className="flex flex-col gap-1.5">
                            <div className="flex items-center justify-between gap-2">
                                <span className="truncate text-body-sm text-text-1" title={task.file_name}>
                                    {task.file_name}
                                </span>
                                <span className="shrink-0 text-caption text-text-3">
                                    {task.status === "uploading"
                                        ? t("dsh.clientDownloadForm.uploading", { percent: task.progress })
                                        : t(STATUS_KEYS[task.status])}
                                </span>
                            </div>
                            <p className="truncate text-caption text-text-3">
                                {task.version} · {task.platform === "windows" ? "Windows" : "macOS"} ·{" "}
                                {t(
                                    task.arch === "arm64"
                                        ? "dsh.clientDownloadPage.archArm64"
                                        : "dsh.clientDownloadPage.archX64",
                                )}
                            </p>
                            {active && (
                                <Progress
                                    value={task.progress}
                                    max={100}
                                    className="h-1.5"
                                    aria-label={t("dsh.clientDownloadForm.uploading", { percent: task.progress })}
                                />
                            )}
                            {task.status === "error" && (
                                <p role="alert" className="break-words text-caption text-danger">
                                    {task.error || t("dsh.clientDownloadForm.uploadFailed")}
                                </p>
                            )}
                            {task.status === "success" && task.has_published_conflict && (
                                <p role="alert" className="break-words text-caption text-danger">
                                    {t("dsh.clientDownloadForm.versionConflictHint")}
                                </p>
                            )}
                        </li>
                    );
                })}
            </ul>
        </aside>
    );
}
