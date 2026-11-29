import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { copyText } from '@/utils';
import ChatLink from './ChatLink';

vi.mock('@/utils', () => ({ copyText: vi.fn().mockResolvedValue(undefined) }));
vi.mock('@/controllers/API/guestLink', () => ({ getGuestLinkApi: vi.fn().mockResolvedValue(null) }));
vi.mock('@/controllers/request', () => ({ showApiError: vi.fn() }));
vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('react-syntax-highlighter', () => ({ Prism: ({ children }: { children: string }) => <pre>{children}</pre> }));

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

it.each([
  { type: 'assistant', noLogin: false, path: '/chat/assistant/auth/42' },
  { type: 'assistant', noLogin: true, path: '/chat/assistant/42' },
  { type: 'flow', noLogin: false, path: '/chat/flow/auth/42' },
  { type: 'flow', noLogin: true, path: '/chat/flow/42' },
])('copies the client URL into the standalone link and both embeds for $path', ({ type, noLogin, path }) => {
  vi.stubGlobal('__APP_ENV__', { WORKSPACE_ORIGIN: 'http://127.0.0.1:4002', BASE_URL: '/platform/' });
  const { container } = render(<MemoryRouter initialEntries={['/publish/42']}>
    <Routes><Route path="/publish/:id" element={<ChatLink type={type} noLogin={noLogin} />} /></Routes>
  </MemoryRouter>);
  const url = 'http://127.0.0.1:4002/workspace' + path;
  const [standalone, embed] = container.querySelectorAll('pre');
  expect(standalone.textContent).toBe(url);
  expect(embed.textContent).toContain(`<iframe\n  src="${url}"`);
  const [copyLink, copyEmbed] = screen.getAllByRole('button');
  fireEvent.click(copyLink);
  expect(copyText).toHaveBeenLastCalledWith(url);
  fireEvent.click(copyEmbed);
  expect(copyText).toHaveBeenLastCalledWith(embed.textContent);

  fireEvent.click(screen.getByText('api.styleTwo'));
  const platformBase = location.origin + '/platform';
  expect(embed.textContent).toContain(`src="${platformBase}/iframe.js"`);
  expect(embed.textContent).toContain(`data-bot-src="${url}"`);
  expect(embed.textContent).toContain(`data-open-icon="${platformBase}/assets/user.png"`);
  expect(embed.textContent).toContain(`data-close-icon="${platformBase}/assets/bisheng/logo-small-dark.png"`);
  fireEvent.click(copyEmbed);
  expect(copyText).toHaveBeenLastCalledWith(embed.textContent);
});

it.each(['', '/custom'])('copies an absolute same-origin production URL with base "%s"', base => {
  vi.stubGlobal('__APP_ENV__', { BASE_URL: base });
  vi.stubEnv('DEV', false);
  const { container } = render(<MemoryRouter initialEntries={['/publish/42']}>
    <Routes><Route path="/publish/:id" element={<ChatLink type="assistant" />} /></Routes>
  </MemoryRouter>);
  expect(container.querySelector('pre')?.textContent).toBe(location.origin + base + '/workspace/chat/assistant/auth/42');
});
