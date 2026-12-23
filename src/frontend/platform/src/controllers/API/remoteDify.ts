import request from '@/controllers/request';

export const REMOTE_DIFY_STATES = ['draft', 'online', 'stopped', 'deleted'] as const;
export type RemoteDifyState = typeof REMOTE_DIFY_STATES[number];

export interface RemoteDifyDraft {
  name: string;
  description: string;
  logo: string | null;
  webapp_url: string;
}

export interface RemoteDifySummary {
  id: string;
  app_kind: 'remote_dify';
  app_state: RemoteDifyState;
}

export interface RemoteDifyPublishStatus {
  release_id: string;
  approval_instance_id: number;
  approval_status: string;
  is_applicant?: boolean;
}

export interface RemoteDifyPublishResult {
  app_state: RemoteDifyState;
  current_release_id: string | null;
  staged_release_id: string | null;
}

export interface RemoteDifyDetail extends RemoteDifySummary {
  name: string;
  description?: string | null;
  logo?: string | null;
  draft_url: string;
  effective_url?: string | null;
  current_release_id?: string | null;
  staged_release_id?: string | null;
  publish_status?: RemoteDifyPublishStatus | null;
}

const basePath = '/api/v1/remote-dify-apps';
const detailPath = (appId: string) => `${basePath}/${encodeURIComponent(appId)}`;

export async function previewRemoteLink(webapp_url: string, signal: AbortSignal): Promise<{ open_mode: 'embed' | 'redirect' }> {
  return await request.post(`${basePath}/preview`, { webapp_url }, { signal, silent: true });
}

export async function createRemoteDify(draft: RemoteDifyDraft): Promise<RemoteDifySummary> {
  return await request.post(basePath, draft, { showError: false });
}

export async function getRemoteDify(appId: string, signal?: AbortSignal): Promise<RemoteDifyDetail> {
  return await request.get(detailPath(appId), { signal, silent: true });
}

export async function updateRemoteDify(appId: string, draft: RemoteDifyDraft): Promise<RemoteDifySummary> {
  return await request.patch(detailPath(appId), draft, { showError: false });
}

export async function publishRemoteDify(appId: string): Promise<RemoteDifyPublishResult> {
  return await request.post(`${detailPath(appId)}/publish`, undefined, { showError: false });
}

export async function changeRemoteDifyState(
  appId: string,
  action: 'stop' | 'resume',
): Promise<{ app_state: RemoteDifyState }> {
  return await request.post(`${detailPath(appId)}/${action}`, undefined, { showError: false });
}

export async function withdrawRemoteDify(appId: string, expectedInstanceId: number): Promise<void> {
  await request.post(`${detailPath(appId)}/withdraw`, { expected_instance_id: expectedInstanceId }, { showError: false });
}
