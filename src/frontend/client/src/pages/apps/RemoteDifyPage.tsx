import { Button } from '@bisheng/ui';
import { useEffect, useState } from 'react';
import { Link, useLocation, useNavigationType, useParams } from 'react-router-dom';
import { launchRemoteDify, type RemoteDifyRelease } from '~/api/remoteDify';
import useLocalize from '~/hooks/useLocalize';
import { normalizeAppChatReturn } from '~/pages/appChat/appChatOrigin';
import { navigateRemoteLink } from './remoteDifyPaths';

function safeRemoteUrl(value: string, redirect: boolean): string | null {
  try {
    const url = new URL(value);
    if (
      !['http:', 'https:'].includes(url.protocol) ||
      (!redirect && url.hostname === window.location.hostname) ||
      (url.origin === window.location.origin && /\/apps\/remote-dify\//i.test(decodeURIComponent(url.pathname))) ||
      url.username ||
      url.password
    ) return null;
    return url.href;
  } catch {
    return null;
  }
}

interface RemoteDifyFrameProps {
  appId: string;
}

function RemoteDifyFrame({ appId }: RemoteDifyFrameProps) {
  const localize = useLocalize();
  const location = useLocation();
  const returnPath = (location.state as { appSurfaceReturn?: unknown } | null)?.appSurfaceReturn;
  const backTo = typeof returnPath === 'string' ? normalizeAppChatReturn(returnPath) : null;
  const navigationType = useNavigationType();
  const [attempt, setAttempt] = useState(0);
  const [release, setRelease] = useState<RemoteDifyRelease | 'unavailable' | 'stopped' | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    void launchRemoteDify(appId, controller.signal).then((result) => {
      if (controller.signal.aborted) return;
      if (typeof result === 'string') {
        setRelease(result);
        return;
      }
      // Older servers only issue approved embed links.
      const mode = result.open_mode ?? 'embed';
      const url = safeRemoteUrl(result.webapp_url, mode === 'redirect');
      if (!url || (mode !== 'embed' && mode !== 'redirect')) {
        setRelease('unavailable');
      } else if (mode === 'redirect' && !backTo) {
        navigateRemoteLink(url);
      } else {
        setRelease({ ...result, webapp_url: url });
        // Restoring a history entry must not open another tab. Keep a link if popups are blocked.
        if (mode === 'redirect' && (navigationType === 'PUSH' || attempt > 0)) {
          navigateRemoteLink(url, '_blank');
        }
      }
    });
    return () => controller.abort();
  }, [appId, attempt, backTo, navigationType]);

  const activeRelease = release && typeof release === 'object' ? release : null;
  const external = activeRelease?.open_mode === 'redirect';
  const externalLink = activeRelease && (
    <Button asChild variant={external ? 'solid' : 'link'}>
      <a href={activeRelease.webapp_url} target="_blank" rel="noopener noreferrer">
        {localize('apps.remote_dify.open_external')}
      </a>
    </Button>
  );

  function handleRetry() {
    setRelease(null);
    setAttempt((previous) => previous + 1);
  }

  return (
    <section className="flex min-h-0 min-w-0 flex-1 flex-col bg-fill-1">
      <header className="flex shrink-0 items-center gap-3 border-b border-border-base px-4 py-2">
        <Button asChild variant="link">
          <Link to={backTo ?? '/apps'}>{localize('apps.remote_dify.back')}</Link>
        </Button>
        {activeRelease && <h1 className="min-w-0 flex-1 truncate text-body font-medium">{activeRelease.name}</h1>}
        {!external && externalLink}
        <Button className="ml-auto shrink-0" color="default" variant="outlined" onClick={handleRetry} disabled={release === null}>
          {localize('apps.remote_dify.retry')}
        </Button>
      </header>
      {external ? (
        <div className="flex flex-1 flex-col items-center justify-center gap-4 px-4 text-center text-body text-text-2">
          <p role="status">{localize('apps.remote_dify.external_hint')}</p>
          {externalLink}
        </div>
      ) : activeRelease ? (
        <iframe
          key={activeRelease.release_id}
          className="min-h-0 w-full flex-1 border-0"
          title={activeRelease.name}
          src={`${__APP_ENV__.BASE_URL}/remote-dify-frame.html`}
          referrerPolicy="no-referrer"
          onLoad={(event) => event.currentTarget.contentWindow?.postMessage(
            { type: 'remote-dify-launch', title: activeRelease.name, url: activeRelease.webapp_url },
            window.location.origin,
          )}
        />
      ) : (
        <div className="grid min-h-0 flex-1 place-items-center px-4 text-center text-body text-text-2">
          <p role={release ? 'alert' : 'status'}>
            {localize(`apps.remote_dify.${release ?? 'loading'}`)}
          </p>
        </div>
      )}
    </section>
  );
}

export function RemoteDifyPage() {
  const { appId = '' } = useParams();
  return <RemoteDifyFrame key={appId} appId={appId} />;
}
