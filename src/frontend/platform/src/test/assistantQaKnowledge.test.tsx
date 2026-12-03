import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import Setting from '@/pages/BuildPage/assistant/editAssistant/Setting';
import { useAssistantStore } from '@/store/assistantStore';
import type { AssistantRuntimeDriver } from '@/types/assistant';

const api = vi.hoisted(() => ({ list: vi.fn(), spaces: vi.fn() }));
vi.mock('@/controllers/API', () => ({ readFileLibDatabase: api.list }));
vi.mock('@/controllers/API/knowledgeSpace', () => ({ getSelectableKnowledgeSpacesApi: api.spaces }));
vi.mock('@/controllers/API/linsight', () => ({ skillApi: { getRuntimeCatalog: async () => [] } }));
vi.mock('@/contexts/locationContext', async () => ({
    locationContext: (await import('react')).createContext({ appConfig: { isPro: false } }),
}));
vi.mock('@/components/Pro/security/AssistantSetting', () => ({ default: () => null }));
vi.mock('@/pages/BuildPage/assistant/editAssistant/ModelSelect', () => ({ default: () => null }));
vi.mock('@/components/bs-comp/sheets/ToolsSheet', () => ({ default: () => null }));
let nextPage: (() => void) | undefined;
afterEach(() => { cleanup(); useAssistantStore.getState().destroy(); vi.resetAllMocks(); vi.unstubAllGlobals(); });

async function open(driver: AssistantRuntimeDriver, savedQa = false) {
    vi.stubGlobal('IntersectionObserver', class {
        constructor(callback: IntersectionObserverCallback) {
            nextPage = () => callback([{ isIntersecting: true } as IntersectionObserverEntry], this as unknown as IntersectionObserver);
        }
        observe() {} disconnect() {} unobserve() {}
    });
    const state = useAssistantStore.getState();
    state.setAssistantDetail({ ...state.assistantState, runtime_driver: driver,
        knowledge_list: [{ id: 1, name: 'Manual', type: 0 }, { id: 3, name: 'Workspace', type: 3 },
            ...(savedQa ? [{ id: 2, name: 'Operations FAQ', type: 1 }] : [])] });
    api.list.mockImplementation(async ({ type, name, cursor }) => ({
        data: type === 1 ? [{ id: cursor ? 4 : 2, name: cursor ? 'More FAQ' : 'Operations FAQ' }] : [{ id: 1, name: 'Manual' }],
        next_cursor: type === 1 && !name && !cursor ? 'next-qa' : null,
    }));
    api.spaces.mockResolvedValue([{ id: 3, name: 'Workspace' }]);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><MemoryRouter><Setting /></MemoryRouter></QueryClientProvider>);
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'build.knowledgeBase' }));
    await user.click(screen.getByRole('combobox'));
    await screen.findByRole('tab', { name: 'build.documentKnowledgeBase' });
    return user;
}

it('selects a paginated QA library alongside documents and spaces and echoes all three when reopened', async () => {
    const user = await open('workstation');
    await user.click(screen.getByRole('tab', { name: 'lib.qaData' }));
    await screen.findByText('Operations FAQ');
    expect(api.list).toHaveBeenCalledWith({ type: 1, name: '', pageSize: 60, action: 'use', cursor: null });
    nextPage!();
    await user.click(await screen.findByText('More FAQ'));
    expect(useAssistantStore.getState().assistantState.knowledge_list).toEqual([
        { id: 1, name: 'Manual', type: 0 }, { id: 3, name: 'Workspace', type: 3 }, { id: 4, name: 'More FAQ', type: 1 },
    ]);
    const search = screen.getByPlaceholderText('build.searchBaseName');
    fireEvent.change(search, { target: { value: 'Operations' } });
    await waitFor(() => expect(api.list).toHaveBeenCalledWith(expect.objectContaining({ name: 'Operations', type: 1, cursor: null })));
    await user.click(screen.getByRole('tab', { name: 'build.knowledgeSpace' }));
    expect(api.spaces).toHaveBeenCalled();
    await user.keyboard('{Escape}');
    expect(screen.getByText('More FAQ')).toBeVisible();
    await user.click(screen.getByRole('combobox'));
    expect(screen.getByRole('tab', { name: 'build.documentKnowledgeBase' })).toHaveAttribute('aria-selected', 'true');
});

it('removes a saved QA binding while retaining both other source types', async () => {
    const user = await open('workstation', true);
    expect(screen.getByText('Operations FAQ')).toBeVisible();
    await user.click(screen.getByRole('tab', { name: 'lib.qaData' }));
    await waitFor(() => expect(screen.getAllByText('Operations FAQ')).toHaveLength(2));
    await user.click(screen.getAllByText('Operations FAQ').find(item => item.closest('[role="dialog"],[data-radix-popper-content-wrapper]'))!);
    expect(useAssistantStore.getState().assistantState.knowledge_list?.map(item => item.id)).toEqual([1, 3]);
});

it('keeps the legacy file and space tabs and never queries QA libraries', async () => {
    await open('legacy');
    expect(screen.getByRole('tab', { name: 'build.knowledgeSpace' })).toBeVisible();
    expect(screen.queryByRole('tab', { name: 'lib.qaData' })).toBeNull();
    expect(api.list).not.toHaveBeenCalledWith(expect.objectContaining({ type: 1 }));
});
