import {
    type ClientPackageUpload,
    uploadClientPackage,
} from "@/controllers/API/clientPackages";
import { showApiError } from "@/controllers/request";
import { useClientPackageUploads } from "@/store/clientPackageUploads";

let nextUploadSequence = 0;

/**
 * Start an installer upload independent of the page component. The request
 * keeps running across SPA navigation while the shared store drives the global
 * progress panel and the admin list refresh counter.
 */
export function startClientPackageUpload(input: ClientPackageUpload): string {
    const id = `client-package-upload-${Date.now()}-${++nextUploadSequence}`;
    useClientPackageUploads.getState().addTask({
        id,
        file_name: input.file.name,
        platform: input.platform,
        arch: input.arch,
        version: input.version,
        size: input.file.size,
        progress: 0,
        status: "uploading",
        error: null,
        has_published_conflict: false,
        created_at: Date.now(),
    });

    void uploadClientPackage(input, {
        silent: true,
        onProgress: (percent) => {
            const current = useClientPackageUploads.getState().tasks.find((task) => task.id === id);
            if (!current || current.status === "success" || current.status === "error") return;
            const progress = Math.max(current.progress, Math.min(100, Math.max(0, percent)));
            useClientPackageUploads.getState().updateTask(id, {
                progress,
                status: progress >= 100 ? "processing" : "uploading",
            });
        },
    })
        .then((saved) => {
            useClientPackageUploads.getState().markSuccess(id, Boolean(saved?.has_published_conflict));
        })
        .catch((cause) => {
            const error = showApiError(cause);
            useClientPackageUploads.getState().updateTask(id, {
                status: "error",
                error: error.message || null,
            });
        });

    return id;
}
