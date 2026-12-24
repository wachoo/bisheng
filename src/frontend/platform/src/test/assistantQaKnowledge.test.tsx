import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import Setting from '@/pages/BuildPage/assistant/editAssistant/Setting';
import { useAssistantStore } from '@/store/assistantStore';
import type { AssistantRuntimeDriver } from '@/types/assistant';

const api = vi.hoisted(() => ({ list: vi.fn(), spaces: vi.fn(), children: vi.fn(), search: vi.fn() }));
vi.mock('@/controllers/API', () => ({ readFileLibDatabase: api.list }));
vi.mock('@/controllers/API/knowledgeSpace', () => ({
    listVisibleSpaces: api.spaces,
    listChildren: api.children,
}));
vi.mock('@/controllers/API/knowledgeFiles', () => ({
    searchSpaceChildren: api.search,
}));
vi.mock('@/hooks/useKnowledgePageScope', () => ({ useKnowledgePageScope: () => ({
    scopes: { ordinary: { identityKey: 'user:7', tenantId: 101, managementTenantId: 101 } },
}) }));
vi.mock('@/controllers/managementScope', () => ({ managementRequestScope: () => 101 }));
vi.mock('@/controllers/API/linsight', () => ({ skillApi: { getRuntimeCatalog: async () => [] } }));
vi.mock('@/contexts/locationContext', async () => ({
    locationContext: (await import('react')).createContext({ appConfig: { isPro: false } }),
}));
vi.mock('@/components/Pro/security/AssistantSetting', () => ({ default: () => null }));
vi.mock('@/pages/BuildPage/assistant/editAssistant/ModelSelect', () => ({ default: () => null }));
vi.mock('@/components/bs-comp/sheets/ToolsSheet', () => ({ default: () => null }));
afterEach(() => { cleanup(); useAssistantStore.getState().destroy(); vi.resetAllMocks(); });

async function open(driver: AssistantRuntimeDriver, savedQa = false, invalidSpace = false) {
    const state = useAssistantStore.getState();
    state.setAssistantDetail({ ...state.assistantState, runtime_driver: driver,
        reference_states: invalidSpace ? [{
            slot_key: 'space:3', target_type: 'knowledge_space', target_id: '3', is_valid: false, state: 'invalid_deleted',
        }] : [],
        knowledge_list: [{ id: 1, name: 'Manual', type: 0 }, { id: 3, name: 'Workspace', type: 3 },
            ...(savedQa ? [{ id: 2, name: 'Operations FAQ', type: 1 }] : [])] });
    api.list.mockImplementation(async ({ name, cursor }) => ({
        data: [{ id: cursor ? 4 : 2, name: cursor ? 'More FAQ' : 'Operations FAQ' }],
        next_cursor: !name && !cursor ? 'next-qa' : null,
    }));
    api.spaces.mockImplementation(async ({ keyword, cursor }) => ({
        data: [{ id: cursor ? 5 : 3, name: cursor ? 'Next space' : 'Workspace' }],
        next_cursor: !keyword && !cursor ? 'next-space' : null,
    }));
    api.children.mockResolvedValue({ data: [], has_more: false, next_cursor: null });
    api.search.mockResolvedValue({ data: [], page: 1, page_size: 20, has_more: false });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}><MemoryRouter><Setting /></MemoryRouter></QueryClientProvider>);
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'build.knowledgeBase' }));
    await user.click(screen.getByRole('combobox'));
    expect(screen.queryByRole('tab', { name: 'build.documentKnowledgeBase' })).toBeNull();
    await waitFor(() => expect(screen.getAllByText('Workspace')).toHaveLength(2));
    expect(api.list).not.toHaveBeenCalled();
    return user;
}

it('adds a QA library without rewriting a historical document binding and reopens on spaces', async () => {
    const user = await open('workstation');
    await user.click(screen.getByRole('tab', { name: 'lib.qaData' }));
    await screen.findByText('Operations FAQ');
    expect(api.list).toHaveBeenCalledWith({ type: 1, name: '', pageSize: 60, action: 'visible', cursor: null });
    await user.click(screen.getByRole('button', { name: 'build.loadMore' }));
    await user.click(await screen.findByText('More FAQ'));
    const search = screen.getByPlaceholderText('build.searchBaseName');
    fireEvent.change(search, { target: { value: 'Operations' } });
    await waitFor(() => expect(api.list).toHaveBeenCalledWith(expect.objectContaining({ name: 'Operations', type: 1, cursor: null })));
    await user.click(screen.getByRole('tab', { name: 'build.knowledgeSpace' }));
    expect(api.spaces).toHaveBeenCalled();
    await user.click(screen.getByRole('button', { name: 'build.applySelection' }));
    expect(useAssistantStore.getState().assistantState.knowledge_list).toEqual([
        { id: 1, name: 'Manual', type: 0 }, { id: 3, name: 'Workspace', type: 3 }, { id: 4, name: 'More FAQ', type: 1 },
    ]);
    expect(screen.getByText('More FAQ')).toBeVisible();
    await user.click(screen.getByRole('combobox'));
    expect(screen.getByRole('tab', { name: 'build.knowledgeSpace' })).toHaveAttribute('aria-selected', 'true');
    expect(api.list.mock.calls.every(([params]) => params.type === 1 && params.action === 'visible')).toBe(true);
});

it.each(['legacy', 'workstation'] as const)('pages, searches and refreshes visible spaces in %s', async driver => {
    const user = await open(driver);
    expect(api.spaces).toHaveBeenCalledWith({ cursor: null, page_size: 60, keyword: '' });
    await user.click(screen.getByRole('button', { name: 'build.loadMore' }));
    await screen.findByText('Next space');
    expect(api.spaces).toHaveBeenCalledWith({ cursor: 'next-space', page_size: 60, keyword: '' });
    fireEvent.change(screen.getByPlaceholderText('build.searchKnowledgeScopePlaceholder'), { target: { value: 'Work' } });
    await waitFor(() => expect(api.spaces).toHaveBeenCalledWith({ cursor: null, page_size: 60, keyword: 'Work' }));
    api.spaces.mockResolvedValue({ data: [{ id: 6, name: 'New space' }], next_cursor: null });
    fireEvent.change(screen.getByPlaceholderText('build.searchKnowledgeScopePlaceholder'), { target: { value: '' } });
    await user.click(screen.getByText('build.refresh'));
    await user.click(await screen.findByText('New space'));
    await user.click(screen.getByRole('button', { name: 'build.applySelection' }));
    expect(useAssistantStore.getState().assistantState.knowledge_list?.map(item => [item.id, item.type]))
        .toEqual([[1, 0], [3, 3], [6, 3]]);
});

it.each(['legacy', 'workstation'] as const)('marks only the invalid space and keeps the document after removal in %s', async driver => {
    const user = await open(driver, false, true);
    await user.click(screen.getByRole('button', { name: 'cancel' }));
    const invalid = screen.getByText('Workspace').closest('.text-danger');
    expect(invalid).toBeInTheDocument();
    expect(screen.getByText('Manual').closest('.text-danger')).toBeNull();
    await user.click(invalid!.querySelector('button')!);
    expect(useAssistantStore.getState().assistantState.knowledge_list).toEqual([{ id: 1, name: 'Manual', type: 0 }]);
    expect(useAssistantStore.getState().assistantState.knowledge_space_scopes).toEqual([]);
});

it('removes a saved QA binding while retaining both other source types', async () => {
    const user = await open('workstation', true);
    expect(screen.getByText('Operations FAQ')).toBeVisible();
    await user.click(screen.getByRole('tab', { name: 'lib.qaData' }));
    await waitFor(() => expect(screen.getAllByText('Operations FAQ')).toHaveLength(2));
    await user.click(screen.getByRole('checkbox', { name: 'Operations FAQ' }));
    await user.click(screen.getByRole('button', { name: 'build.applySelection' }));
    expect(useAssistantStore.getState().assistantState.knowledge_list?.map(item => item.id)).toEqual([1, 3]);
});

it('offers only knowledge spaces in the legacy assistant', async () => {
    await open('legacy');
    expect(screen.queryByRole('tab')).toBeNull();
    expect(api.list).not.toHaveBeenCalled();
});
