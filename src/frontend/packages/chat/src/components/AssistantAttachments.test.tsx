import locale from '../../../locales/src/shared/zh-Hans.json';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useRef } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useAssistantAttachments, type PreparedAttachment } from './AssistantAttachments';
import { ConversationComposer } from './ConversationComposer';
import { ConversationMessages } from './ConversationMessages';
import { normalizeHistory } from '../core/normalizeHistory';

const t = (key: string) => locale.app_chat.assistantFiles[key as keyof typeof locale.app_chat.assistantFiles];
beforeEach(() => {
  class TestURL extends URL {
    static createObjectURL = vi.fn((file: Blob) => 'blob:test-' + (file as File).name);
    static revokeObjectURL = vi.fn();
  }
  vi.stubGlobal('URL', TestURL);
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
function Composer({ prepare, canExecute = true, scope = 'assistant/session' }: { prepare: (file: File, ocr: boolean, probe: boolean) => Promise<PreparedAttachment>; canExecute?: boolean; scope?: string }) {
  const input = useRef<HTMLTextAreaElement>(null);
  const draft = useAssistantAttachments(scope, prepare, t);
  return <ConversationComposer inputRef={input} canExecute={canExecute} onSend={() => undefined}
    labels={{ send: '发送', stop: '停止', restart: '重试' }} attachments={draft.controls} onPaste={draft.onPaste}
    onDropFiles={draft.files} busy={draft.busy} hasAttachments={draft.hasAttachments} />;
}

it('folds multiline clipboard text, retains its contents and supports removal', () => {
  render(<Composer prepare={vi.fn()} />);
  const text = 'console.log(1);\n'.repeat(12);
  fireEvent.paste(screen.getByRole('textbox'), { clipboardData: { items: [], getData: () => text } });
  const details = screen.getByText(/粘贴的文本 ·/).closest('details')!;
  expect(details.open).toBe(false);
  expect(details.querySelector('pre')?.textContent).toBe(text);
  fireEvent.click(screen.getByRole('button', { name: '移除 粘贴的文本' }));
  expect(details.isConnected).toBe(false);
});

it('waits for explicit OCR choice and prevents sending pending or failed files', async () => {
  const file = new File(['x'], 'screen.png', { type: 'image/png' });
  const prepare = vi.fn().mockResolvedValueOnce({ requires_choice: true, can_ocr: true, can_probe: false, message: '需要 OCR' })
    .mockResolvedValueOnce({ error: '解析失败' }).mockResolvedValueOnce({ kind: 'ocr', name: file.name, content: 'read text' });
  render(<Composer prepare={prepare} />);
  fireEvent.paste(screen.getByRole('textbox'), { clipboardData: { items: [{ kind: 'file', getAsFile: () => file }] } });
  await screen.findByText('使用 OCR');
  expect(screen.getByRole('img', { name: 'screen.png' }).getAttribute('src')).toBe('blob:test-screen.png');
  expect(screen.getByRole('button', { name: '发送' }).hasAttribute('disabled')).toBe(true);
  fireEvent.click(screen.getByText('使用 OCR'));
  await screen.findByText('重试');
  expect(screen.getByRole('button', { name: /放大图片 screen.png/ })).toBeTruthy();
  expect(prepare).toHaveBeenNthCalledWith(2, file, true, false);
  fireEvent.click(screen.getByText('重试'));
  await waitFor(() => expect(screen.getByRole('button', { name: '发送' }).hasAttribute('disabled')).toBe(false));
  expect(screen.getByText('read text')).toBeTruthy();
  expect(URL.createObjectURL).toHaveBeenCalledTimes(1);
});

it('previews the pasted image before preparation completes, restores focus on Escape and releases each local URL', async () => {
  let complete: (value: PreparedAttachment) => void = () => undefined;
  const prepare = vi.fn(() => new Promise<PreparedAttachment>(done => { complete = done; }));
  const view = render(<Composer prepare={prepare} />);
  const file = new File([new Uint8Array(7987)], 'photo.png', { type: 'image/png' });
  const paste = () => fireEvent.paste(screen.getByRole('textbox'), { clipboardData: { items: [{ kind: 'file', getAsFile: () => file }] } });
  paste();
  const thumbnail = screen.getByRole('button', { name: '放大图片 photo.png · PNG · 7.8 KB' });
  expect(thumbnail.title).toBe('photo.png · PNG · 7.8 KB');
  expect(screen.getByText('正在读取…')).toBeTruthy();
  thumbnail.focus();
  expect(thumbnail.matches('.dsh-composer-thumbnail[data-composer-resource]')).toBe(true);
  fireEvent.keyDown(thumbnail, { key: 'Enter' });
  expect(screen.getByRole('dialog').querySelector('img')?.getAttribute('src')).toBe('blob:test-photo.png');
  fireEvent.keyDown(screen.getByRole('button', { name: '关闭图片预览' }), { key: 'Escape' });
  await waitFor(() => expect(document.activeElement).toBe(thumbnail));
  fireEvent.click(screen.getByRole('button', { name: '移除 photo.png' }));
  expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:test-photo.png');
  await act(async () => complete({ kind: 'image', name: file.name, content: 'data:image/png;base64,YQ==' }));
  expect(screen.queryByRole('img')).toBeNull();
  paste();
  view.rerender(<Composer prepare={prepare} scope="new-session" />);
  expect(URL.revokeObjectURL).toHaveBeenCalledTimes(2);
  paste();
  view.unmount();
  expect(URL.revokeObjectURL).toHaveBeenCalledTimes(3);
});

it('uses the workbench keyboard controls for mixed files and respects IME and read-only state', async () => {
  const prepare = vi.fn(async (file: File): Promise<PreparedAttachment> => file.type === 'image/png'
    ? { kind: 'image', name: file.name, content: 'data:image/png;base64,YQ==' }
    : { kind: 'document', name: file.name, content: 'note' });
  const view = render(<Composer prepare={prepare} />);
  const input = screen.getByRole('textbox') as HTMLTextAreaElement;
  fireEvent.drop(input, { dataTransfer: { files: [new File(['x'], 'one.md'), new File(['x'], 'two.png', { type: 'image/png' })] } });
  await screen.findByText('note');
  input.focus();
  fireEvent.compositionStart(input);
  fireEvent.keyDown(input, { key: 'Backspace' });
  fireEvent.compositionEnd(input);
  expect(screen.getByRole('img', { name: 'two.png' })).toBeTruthy();
  view.rerender(<Composer prepare={prepare} canExecute={false} />);
  fireEvent.keyDown(input, { key: 'Backspace' });
  expect(screen.getByRole('img', { name: 'two.png' })).toBeTruthy();
  view.rerender(<Composer prepare={prepare} />);
  fireEvent.keyDown(input, { key: 'ArrowLeft' });
  expect(document.activeElement).toBe(screen.getByRole('button', { name: /放大图片 two.png/ }));
  fireEvent.keyDown(document.activeElement!, { key: 'Backspace' });
  expect(screen.queryByRole('img')).toBeNull();
  expect(document.activeElement?.textContent).toContain('one.md');
  fireEvent.keyDown(document.activeElement!, { key: 'Delete' });
  expect(screen.queryByText('note')).toBeNull();
  expect(document.activeElement).toBe(input);
});

it('renders saved images, documents and unavailable image placeholders together in a user message', () => {
  const content = 'data:image/png;base64,YQ==';
  const user = { input: '归档内容', assistant_attachments: [
    { name: 'saved.png', kind: 'image', content }, { name: 'notes.md', kind: 'document', content: 'note' },
    { name: 'missing.png', kind: 'image' }, { name: 'ocr.png', kind: 'ocr', content: 'extracted' },
  ] };
  const messages = normalizeHistory([{ category: 'question', is_bot: false, message: JSON.stringify(user), end: true }], { mode: 'assistant', sessionKey: 'saved' });
  render(<ConversationMessages messages={messages} canExecute={false} labels={{ attachmentText: t, confirm: '', confirmed: '', thinking: '', completed: '' }} slots={{ content: text => text }} />);
  expect(screen.getByRole('button', { name: '放大图片 saved.png · PNG · 1 B' }).querySelector('img')?.getAttribute('src')).toBe(content);
  expect(screen.getByText('note').closest('details')).toBeTruthy();
  expect(screen.getByText('extracted').closest('details')).toBeTruthy();
  expect(screen.getByRole('status').textContent).toContain('missing.png');
  expect(URL.createObjectURL).not.toHaveBeenCalled();
});

it('prepares dropped files in order, observes the attachment limit and ignores drops in read-only mode', async () => {
  const prepare = vi.fn(async (file: File): Promise<PreparedAttachment> => ({ kind: 'document', name: file.name, content: 'ready' }));
  const { rerender } = render(<Composer prepare={prepare} />);
  const input = screen.getByRole('textbox');
  const files = Array.from({ length: 51 }, (_, index) => new File(['sample'], `document-${index}.txt`));
  expect(fireEvent.dragOver(input, { dataTransfer: { types: ['text/plain'] } })).toBe(true);
  expect(fireEvent.dragOver(input, { dataTransfer: { types: ['Files'] } })).toBe(false);
  expect(fireEvent.drop(input, { dataTransfer: { files } })).toBe(false);
  await waitFor(() => expect(input.parentElement?.closest('.bisheng-composer-shell')?.querySelectorAll('details')).toHaveLength(50));
  expect(prepare.mock.calls.map(([file]) => file)).toEqual(files.slice(0, 50));
  expect(screen.getByRole('alert').textContent).toBe(locale.app_chat.assistantFiles.countLimit);
  fireEvent.click(screen.getByRole('button', { name: '移除 document-0.txt' }));
  rerender(<Composer canExecute={false} prepare={prepare} />);
  expect(fireEvent.drop(input, { dataTransfer: { files: files.slice(-1) } })).toBe(false);
  expect(prepare).toHaveBeenCalledTimes(50);
});
