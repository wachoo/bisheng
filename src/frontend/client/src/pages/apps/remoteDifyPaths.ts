import type { AppItem } from '~/@types/app';

export const REMOTE_DIFY_FLOW_TYPE = 40;
export const REMOTE_DIFY_ROUTE = 'apps/remote-dify/:appId';

export function isRemoteDifyApp(app: Pick<AppItem, 'app_kind'> & { flow_type?: number | string }): boolean {
  return app.app_kind === 'remote_dify' || Number(app.flow_type) === REMOTE_DIFY_FLOW_TYPE;
}

export function remoteDifyPath(appId: string): string {
  return `/apps/remote-dify/${encodeURIComponent(appId)}`;
}

export function navigateRemoteLink(url: string, target: '_self' | '_blank' = '_self') {
  if (target === '_blank') {
    window.open(url, '_blank', 'noopener,noreferrer');
    return;
  }
  // The launch route must not re-open the destination on browser Back.
  window.location.replace(url);
}
