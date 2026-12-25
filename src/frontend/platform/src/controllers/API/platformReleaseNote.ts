import request from "@/controllers/request";

export interface PlatformReleaseNoteEntry {
  version: string;
  title: string;
  content: string;
  updated_at: string;
  active: boolean;
  pending: boolean;
}

export interface PlatformReleaseNote {
  revision: number;
  active_version: string | null;
  published_at: string | null;
  current_version?: string;
  notes: PlatformReleaseNoteEntry[];
}

export interface PlatformReleaseNotice {
  revision: number;
  version: string;
  title: string;
  content: string;
  published_at: string | null;
}

export interface PlatformReleaseNoteUpdate {
  version: string;
  title: string;
  content: string;
  published: boolean;
}

const path = "/api/v1/settings/platform-release-note";
const options = { managementContext: "independent" as const, silent: true };

export const getPlatformReleaseNote = () =>
  request.get<unknown, PlatformReleaseNote>(path, options);

export const savePlatformReleaseNote = (data: PlatformReleaseNoteUpdate) =>
  request.put<unknown, PlatformReleaseNote>(path, data, options);
