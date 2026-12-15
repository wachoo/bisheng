import type { ClientPackageArch, ClientPackagePlatform } from "@/controllers/API/clientPackages";
import { create } from "zustand";

export type ClientPackageUploadStatus = "uploading" | "processing" | "success" | "error";

export interface ClientPackageUploadTask {
    id: string;
    file_name: string;
    platform: ClientPackagePlatform;
    arch: ClientPackageArch;
    version: string;
    size: number;
    progress: number;
    status: ClientPackageUploadStatus;
    error: string | null;
    has_published_conflict: boolean;
    created_at: number;
}

interface ClientPackageUploadsState {
    tasks: ClientPackageUploadTask[];
    /** Increments when an upload lands, so an open list view can refresh. */
    revision: number;
    addTask: (task: ClientPackageUploadTask) => void;
    updateTask: (id: string, patch: Partial<ClientPackageUploadTask>) => void;
    markSuccess: (id: string, hasPublishedConflict: boolean) => void;
    clearFinished: () => void;
}

/**
 * C7: this store only owns upload state. The HTTP call lives in the page's
 * upload manager and feeds progress into these actions.
 */
export const useClientPackageUploads = create<ClientPackageUploadsState>((set) => ({
    tasks: [],
    revision: 0,
    addTask: (task) => set((state) => ({ tasks: [...state.tasks, task] })),
    updateTask: (id, patch) =>
        set((state) => ({
            tasks: state.tasks.map((task) => (task.id === id ? { ...task, ...patch } : task)),
        })),
    markSuccess: (id, hasPublishedConflict) =>
        set((state) => ({
            tasks: state.tasks.map((task) =>
                task.id === id
                    ? {
                          ...task,
                          status: "success",
                          progress: 100,
                          error: null,
                          has_published_conflict: hasPublishedConflict,
                      }
                    : task,
            ),
            revision: state.revision + 1,
        })),
    clearFinished: () =>
        set((state) => ({
            tasks: state.tasks.filter((task) => task.status === "uploading" || task.status === "processing"),
        })),
}));
