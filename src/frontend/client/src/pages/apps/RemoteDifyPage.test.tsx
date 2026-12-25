import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Link, MemoryRouter, Route, Routes } from 'react-router-dom';
import request from '~/api/request';
import { RemoteDifyPage } from './RemoteDifyPage';
import { navigateRemoteLink } from './remoteDifyPaths';

jest.mock('./remoteDifyPaths', () => ({ navigateRemoteLink: jest.fn() }));
jest.mock('~/api/request', () => ({ __esModule: true, default: { post: jest.fn() } }));
jest.mock('~/hooks/useLocalize', () => ({ __esModule: true, default: () => (key: string) => key }));

const appPath = '/apps/remote-dify/remote-app';

function renderPage(entry: string | { pathname: string; state: { appSurfaceReturn: string } } = appPath) {
  return render(
    <MemoryRouter initialEntries={[entry]} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes>
        <Route path="/apps" element={<Link to={appPath} state={{ appSurfaceReturn: '/apps' }}>Launch</Link>} />
        <Route path="/apps/remote-dify/:appId" element={<RemoteDifyPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const post = request.post as jest.Mock;

it.each([
  'http://114.252.44.146:12345/chat/example',
  'https://portal.example/page?lang=zh#/docs',
  'http://portal.example:38080/next-chats/share?shared_id=demo&from=chat&auth=sample-only&theme=light',
])(
  'uses one new tab and keeps a manual link for card launches of %s', async (webapp_url) => {
    post.mockResolvedValueOnce({ status_code: 200, data: { name: 'App', webapp_url, open_mode: 'redirect' } });
    renderPage('/apps');
    fireEvent.click(screen.getByText('Launch'));
    const link = await screen.findByRole('link', { name: 'apps.remote_dify.open_external' });
    expect(navigateRemoteLink).toHaveBeenCalledTimes(1);
    expect(navigateRemoteLink).toHaveBeenCalledWith(webapp_url, '_blank');
    expect(link).toHaveAttribute('href', webapp_url);
    expect(link).toHaveAttribute('target', '_blank');
    expect(link).toHaveAttribute('rel', 'noopener noreferrer');
    expect(document.querySelector('iframe')).toBeNull();
  },
);

it('does not reopen an external tab when restoring a workbench history entry', async () => {
  const webapp_url = 'http://114.252.44.146:12345/chat/example';
  post.mockResolvedValueOnce({ status_code: 200, data: { name: 'App', webapp_url, open_mode: 'redirect' } });
  renderPage({ pathname: appPath, state: { appSurfaceReturn: '/apps' } });
  await screen.findByRole('link', { name: 'apps.remote_dify.open_external' });
  expect(navigateRemoteLink).not.toHaveBeenCalled();
  expect(document.querySelector('iframe')).toBeNull();
});

it('opts into external navigation and never frames redirect URLs', async () => {
  const webapp_url = 'https://portal.example/reports?lang=zh#/departments/12';
  post.mockResolvedValueOnce({ status_code: 200, data: { webapp_url, open_mode: 'redirect' } });
  renderPage();
  await waitFor(() => expect(navigateRemoteLink).toHaveBeenCalledWith(webapp_url));
  expect(post.mock.calls.at(-1)[2].params).toEqual({ supports_redirect: true });
  expect(document.querySelector('iframe')).toBeNull();
  post.mockClear();
});

it.each(['javascript:alert(1)', 'https://a:b@portal.example/', window.location.origin + '/apps/remote-dify/other'])(
  'does not redirect to %s', async (webapp_url) => {
    (navigateRemoteLink as jest.Mock).mockClear();
    post.mockResolvedValueOnce({ status_code: 200, data: { webapp_url, open_mode: 'redirect' } });
    renderPage();
    await screen.findByRole('alert');
    expect(navigateRemoteLink).not.toHaveBeenCalled();
    post.mockClear();
  },
);

it('opens HTTPS and HTTP releases in the isolated frame and fetches a fresh release on retry', async () => {
  post.mockResolvedValueOnce({ status_code: 200, data: { name: 'Dify App', webapp_url: 'https://dify.example/chat/one', release_id: 'one' } });
  post.mockResolvedValueOnce({ status_code: 200, data: { name: 'Dify App', webapp_url: 'http://dify.example/chat/two', release_id: 'two' } });
  renderPage();
  const frame = await screen.findByTitle('Dify App');
  expect(screen.getByRole('link', { name: 'apps.remote_dify.open_external' })).toHaveAttribute(
    'href', 'https://dify.example/chat/one',
  );
  expect(post.mock.calls[0][0]).toBe('/api/v1/workbench/remote-dify/remote-app/launch');
  expect(frame).toHaveAttribute('referrerpolicy', 'no-referrer');
  expect(frame).toHaveAttribute('src', `${__APP_ENV__.BASE_URL}/remote-dify-frame.html`);
  const sendLaunch = jest.spyOn((frame as HTMLIFrameElement).contentWindow!, 'postMessage');
  fireEvent.load(frame);
  expect(sendLaunch).toHaveBeenCalledWith(
    { type: 'remote-dify-launch', title: 'Dify App', url: 'https://dify.example/chat/one' },
    window.location.origin,
  );
  fireEvent.click(screen.getByRole('button', { name: 'apps.remote_dify.retry' }));
  await waitFor(() => expect(screen.getByTitle('Dify App')).not.toBe(frame));
  expect(frame).not.toBeInTheDocument();
  const nextFrame = screen.getByTitle('Dify App') as HTMLIFrameElement;
  const sendNext = jest.spyOn(nextFrame.contentWindow!, 'postMessage');
  fireEvent.load(nextFrame);
  expect(sendNext).toHaveBeenCalledWith(
    { type: 'remote-dify-launch', title: 'Dify App', url: 'http://dify.example/chat/two' },
    window.location.origin,
  );
  expect(post).toHaveBeenCalledTimes(2);
});

it.each([
  'javascript:void(0)',
  `http://${window.location.hostname}:8080/chat/one`,
  `https://${window.location.hostname}:9443/chat/one`,
  `https://employee:password@dify.example/chat/one`,
])('does not mount an iframe for %s', async (webapp_url) => {
  post.mockResolvedValueOnce({ status_code: 200, data: { name: 'Dify App', webapp_url, release_id: 'one' } });
  renderPage();
  await screen.findByRole('alert');
  expect(screen.queryByTitle('Dify App')).not.toBeInTheDocument();
});

it('reports a stopped app and keeps workbench navigation available', async () => {
  post.mockRejectedValueOnce({ status_code: 16102 });
  renderPage();
  expect(await screen.findByRole('alert')).toHaveTextContent('apps.remote_dify.stopped');
  expect(screen.getByRole('link', { name: 'apps.remote_dify.back' })).toHaveAttribute('href', '/apps');
  expect(document.querySelector('iframe')).toBeNull();
});
