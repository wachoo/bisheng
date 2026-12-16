import request from "@/controllers/request";

export type ClientPackagePlatform = "windows" | "macos";
/** Processor build: Intel/AMD64 vs Apple Silicon. Windows only ships x64. */
export type ClientPackageArch = "x64" | "arm64";

export interface ClientPackagePublic {
    id: string;
    platform: ClientPackagePlatform;
    arch: ClientPackageArch;
    version: string;
    file_name: string;
    size: number;
    /** Lowercase SHA-256 of the installer; null for legacy rows uploaded before hashing existed. */
    sha256: string | null;
    /** Multi-paragraph release notes, stored verbatim apart from newline normalization. */
    changelog: string | null;
    published_at: string | null;
    download_url: string | null;
}

export interface ClientPackageAdmin extends ClientPackagePublic {
    published: boolean;
    created_at: string;
    /** Another published installer already uses this platform/arch/version. */
    has_published_conflict: boolean;
}

export interface ClientPackageUpload {
    platform: ClientPackagePlatform;
    arch: ClientPackageArch;
    version: string;
    file: File;
}

export interface ClientPackageUploadOptions {
    onProgress?: (percent: number) => void;
    silent?: boolean;
}

const adminBase = "/api/v1/dsh/admin/client-packages";

export const getPublishedClientPackages = (signal?: AbortSignal) =>
    request.get<unknown, ClientPackagePublic[]>("/api/v1/client-packages", { signal });

export const getAdminClientPackages = (signal?: AbortSignal) =>
    request.get<unknown, ClientPackageAdmin[]>(adminBase, { signal });

export const uploadClientPackage = (
    { platform, arch, version, file }: ClientPackageUpload,
    options: ClientPackageUploadOptions = {},
) => {
    const body = new FormData();
    body.append("platform", platform);
    body.append("arch", arch);
    body.append("version", version);
    body.append("file", file);
    return request.post<unknown, ClientPackageAdmin>(adminBase, body, {
        silent: options.silent,
        onUploadProgress: options.onProgress
            ? (event: { loaded?: number; total?: number }) => {
                  const total = event.total && event.total > 0 ? event.total : file.size;
                  const percent =
                      total > 0 ? Math.min(100, Math.round(((event.loaded ?? 0) * 100) / total)) : 0;
                  options.onProgress?.(percent);
              }
            : undefined,
    });
};

export interface ClientPackageUpdate {
    platform?: ClientPackagePlatform;
    arch?: ClientPackageArch;
    version?: string;
    changelog?: string | null;
}

export const updateClientPackage = (id: string, update: ClientPackageUpdate) =>
    request.patch<unknown, ClientPackageAdmin>(`${adminBase}/${id}`, update);

export const setClientPackagePublished = (id: string, published: boolean) =>
    request.patch<unknown, ClientPackageAdmin>(`${adminBase}/${id}`, { published });

export const deleteClientPackage = (id: string) =>
    request.delete<unknown, null>(`${adminBase}/${id}`);
