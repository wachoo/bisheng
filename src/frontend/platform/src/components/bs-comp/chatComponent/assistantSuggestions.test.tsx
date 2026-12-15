import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ComponentType } from 'react';
import { afterEach, expect, it, vi } from 'vitest';
import ChatComponent from './index';
import { createMessageStore, MessageStoreProvider, useMessageStore } from './messageStore';

const upload = vi.hoisted(() => vi.fn());
vi.mock('@/controllers/request', () => ({ default: { post: upload }, managementStreamUrl: (url: string) => url }));
vi.mock('@/controllers/API', () => ({ getChatHistory: vi.fn() }));
vi.mock('@/components/bs-comp/appChat/PlatformConversationMessages', () => ({ PlatformConversationMessages: () => null }));
vi.mock('@/components/voiceFunction/audioPlayerStore', () => ({ useAudioStore: () => ({ isLoading: false }) }));
vi.mock('@/components/voiceFunction/speechToText', () => ({ default: () => null }));
vi.mock('@/hooks/useVoiceDraft', () => ({ useVoiceDraft: () => ({ busy: false, handleEdit: vi.fn() }) }));
vi.mock('@/hooks/useWorkbenchRuntimeConfig', () => ({ useWorkbenchRuntimeConfig: () => ({}) }));
vi.mock('@/contexts/locationContext', async () => ({
    locationContext: (await import('react')).createContext({ appConfig: {} }),
}));

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

async function openPreview() {
    const send = vi.fn();
    const connections: (() => void)[] = [];
    vi.stubGlobal('WebSocket', class {
        send = send;
        onopen?: () => void;
        constructor() { connections.push(() => this.onopen?.()); }
        close() {}
    });
    const file = { name: 'preview.txt', content: 'test', kind: 'document' };
    let finish!: () => void;
    upload.mockReturnValueOnce(new Promise(resolve => { finish = () => resolve(file); }));
    let panel!: ReturnType<ReturnType<typeof createMessageStore>['getState']>;
    function Harness() {
        panel = useMessageStore();
        return null;
    }
    // The legacy host infers never[] and undefined from its default props.
    const Preview = ChatComponent as unknown as ComponentType<{
        assistantId: string; questions: string[]; wsUrl: string; onBeforSend: (action: string, text: string) => unknown[];
    }>;
    render(<MessageStoreProvider><Harness /><Preview assistantId="assistant" questions={['Summarize']}
        wsUrl="localhost/preview?debug=true" onBeforSend={(_, input) => [{ inputs: { input } }, 'input']} /></MessageStoreProvider>);
    fireEvent.change(screen.getByLabelText('shared:app_chat.assistantFiles.pick'), {
        target: { files: [new File([file.content], file.name, { type: 'text/plain' })] },
    });
    fireEvent.click(screen.getByText('Summarize'));
    expect(screen.getByText('Summarize')).toBeVisible();
    expect(send).not.toHaveBeenCalled();
    await act(async () => finish());
    return { send, connections, panel, file };
}

it('keeps a preview suggestion available during upload and submits the attachment with that question', async () => {
    const { send, connections, file } = await openPreview();
    send.mockImplementationOnce(() => { throw new Error('offline'); });
    fireEvent.click(screen.getByText('Summarize'));
    fireEvent.click(screen.getByText('Summarize'));
    expect(send).not.toHaveBeenCalled();
    await act(async () => connections[0]());
    expect(send).toHaveBeenCalledOnce();
    expect(screen.getByLabelText(/remove preview\.txt/)).toBeInTheDocument();
    send.mockClear();
    fireEvent.click(screen.getByText('Summarize'));
    await waitFor(() => expect(send).toHaveBeenCalledOnce());
    expect(JSON.parse(send.mock.calls[0][0]).inputs).toEqual({ input: 'Summarize', assistant_attachments: [file] });
    expect(screen.queryByLabelText(/remove preview\.txt/)).toBeNull();
    expect(screen.queryByText('Summarize')).toBeNull();
});

it('discards a pending suggestion and its attachments when the preview is cleared', async () => {
    const { send, connections, panel } = await openPreview();
    fireEvent.click(screen.getByText('Summarize'));
    act(() => { panel.destory(); panel.startNewRound('Reset'); });
    await act(async () => connections[0]());
    expect(send).not.toHaveBeenCalled();
    expect(screen.queryByLabelText(/remove preview\.txt/)).toBeNull();
    fireEvent.click(screen.getByText('Summarize'));
    await act(async () => connections[1]());
    expect(send).toHaveBeenCalledOnce();
    expect(JSON.parse(send.mock.calls[0][0]).inputs).toEqual({ input: 'Summarize' });
});
