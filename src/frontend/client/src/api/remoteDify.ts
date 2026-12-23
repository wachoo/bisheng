import request from './request';

export interface RemoteDifyRelease {
  name: string;
  webapp_url: string;
  release_id: string;
  open_mode?: 'embed' | 'redirect';
}

interface LaunchResponse {
  status_code: number;
  data?: RemoteDifyRelease;
}

export async function launchRemoteDify(
  appId: string,
  signal: AbortSignal,
): Promise<RemoteDifyRelease | 'unavailable' | 'stopped'> {
  try {
    const response: LaunchResponse = await request.post(
      `/api/v1/workbench/remote-dify/${encodeURIComponent(appId)}/launch`,
      undefined,
      { params: { supports_redirect: true }, signal, showError: false, skip403Redirect: true, skipMaintenance: true },
    );
    if (response.status_code === 200 && response.data) return response.data;
    return response.status_code === 16102 ? 'stopped' : 'unavailable';
  } catch (error) {
    const failure = error as { status_code?: number; response?: { data?: { status_code?: number } } };
    const code = failure?.status_code ?? failure?.response?.data?.status_code;
    return code === 16102 ? 'stopped' : 'unavailable';
  }
}
