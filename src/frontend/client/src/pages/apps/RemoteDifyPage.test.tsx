import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import request from '~/api/request';
import { RemoteDifyPage } from './RemoteDifyPage';

jest.mock('~/api/request', () => ({ __esModule: true, default: { post: jest.fn() } }));
jest.mock('~/hooks/useLocalize', () => ({ __esModule: true, default: () => (key: string) => key }));

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/apps/remote-dify/remote-app']} future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes>
        <Route path="/apps/remote-dify/:appId" element={<RemoteDifyPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const post = request.post as jest.Mock;

it('opens HTTPS and HTTP releases in the isolated frame and fetches a fresh release on retry', async () => {
  post.mockResolvedValueOnce({ status_code: 200, data: { name: 'Dify App', webapp_url: 'https://dify.example/chat/one', release_id: 'one' } });
  post.mockResolvedValueOnce({ status_code: 200, data: { name: 'Dify App', webapp_url: 'http://dify.example/chat/two', release_id: 'two' } });
  renderPage();
  const frame = await screen.findByTitle('Dify App');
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
