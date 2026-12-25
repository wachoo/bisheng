import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Setting from '@/pages/BuildPage/assistant/editAssistant/Setting';
import {
    getEffectiveSpaceScopes,
} from '@/pages/BuildPage/assistant/editAssistant/knowledgeScope';
import { useAssistantStore } from '@/store/assistantStore';
import type { AssistantDetail } from '@/types/assistant';

const api = vi.hoisted(() => ({
    listQa: vi.fn(),
    listSpaces: vi.fn(),
    listChildren: vi.fn(),
    searchSpaceChildren: vi.fn(),
}));

vi.mock('@/controllers/API', () => ({ readFileLibDatabase: api.listQa }));
vi.mock('@/controllers/API/knowledgeSpace', () => ({
    listVisibleSpaces: api.listSpaces,
    listChildren: api.listChildren,
}));
vi.mock('@/controllers/API/knowledgeFiles', () => ({
    listSpaceFolderParents: async (_space: number, id: number) => [
        { id: 10, file_name: 'Documents' },
        { id, file_name: id === 42 ? 'HR Policies' : 'Handbook.pdf' },
    ],
    searchSpaceChildren: api.searchSpaceChildren,
}));
vi.mock('@/hooks/useKnowledgePageScope', () => ({
    useKnowledgePageScope: () => ({
        scopes: { ordinary: { identityKey: 'user:7', tenantId: 101, managementTenantId: 101 } },
    }),
}));
vi.mock('@/controllers/managementScope', () => ({ managementRequestScope: () => 101 }));
vi.mock('@/controllers/API/linsight', () => ({
    skillApi: { getRuntimeCatalog: async () => [] },
}));
vi.mock('@/contexts/locationContext', async () => ({
    locationContext: (await import('react')).createContext({ appConfig: { isPro: false } }),
}));
vi.mock('@/components/Pro/security/AssistantSetting', () => ({ default: () => null }));
vi.mock('@/pages/BuildPage/assistant/editAssistant/ModelSelect', () => ({ default: () => null }));
vi.mock('@/components/bs-comp/sheets/ToolsSheet', () => ({ default: () => null }));

afterEach(() => {
    cleanup();
    useAssistantStore.getState().destroy();
    vi.resetAllMocks();
});

function renderSetting(initial?: Partial<AssistantDetail>) {
    const state = useAssistantStore.getState();
    state.setAssistantDetail({
        ...state.assistantState,
        runtime_driver: 'workstation',
        knowledge_list: [],
        knowledge_space_scopes: undefined,
        ...initial,
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
        <QueryClientProvider client={client}>
            <MemoryRouter>
                <Setting />
            </MemoryRouter>
        </QueryClientProvider>,
    );
}

describe('assistant knowledge scope picker (F125)', () => {
    it('expands space and nested folders without selecting, then applies multi-select across folders and spaces', async () => {
        api.listSpaces.mockResolvedValue({
            data: [
                { id: 1, name: 'Primary Space' },
                { id: 2, name: 'Secondary Space' },
            ],
            next_cursor: null,
        });
        api.listChildren.mockImplementation(async (spaceId: number, query: { parent_id?: number | null }) => {
            if (spaceId === 1 && query.parent_id == null) {
                return {
                    data: [{ id: 10, knowledge_id: 1, file_name: 'Finance', file_type: 0 }],
                    has_more: false,
                    next_cursor: null,
                };
            }
            if (spaceId === 1 && query.parent_id === 10) {
                return {
                    data: [
                        { id: 11, knowledge_id: 1, file_name: 'Policy', file_type: 0 },
                        { id: 12, knowledge_id: 1, file_name: 'Budget.pdf', file_type: 1 },
                    ],
                    has_more: false,
                    next_cursor: null,
                };
            }
            return { data: [], has_more: false, next_cursor: null };
        });

        renderSetting();
        const user = userEvent.setup();
        await user.click(screen.getByRole('button', { name: 'build.knowledgeBase' }));
        await user.click(screen.getByRole('combobox'));

        await screen.findByText('Primary Space');
        await user.click(screen.getByRole('button', { name: 'build.expandFolder Primary Space' }));
        await screen.findByText('Finance');
        await user.click(screen.getByRole('button', { name: 'build.expandFolder Finance' }));
        await screen.findByText('Policy');
        await screen.findByText('Budget.pdf');

        // Expanding alone must not select anything.
        expect(useAssistantStore.getState().assistantState.knowledge_space_scopes).toBeUndefined();

        const root = screen.getByRole('checkbox', { name: 'Primary Space' });
        const finance = screen.getByRole('checkbox', { name: 'Finance' });
        const policy = screen.getByRole('checkbox', { name: 'Policy' });
        await user.click(root);
        expect(finance).toBeChecked();
        expect(policy).toBeChecked();
        await user.click(policy);
        await waitFor(() => expect(finance).toBePartiallyChecked());
        expect(root).toBePartiallyChecked();
        expect(screen.getByRole('checkbox', { name: 'Budget.pdf' })).toBeChecked();
        await user.click(finance);
        expect(policy).toBeChecked();
        await user.click(finance);
        expect(policy).not.toBeChecked();
        await user.click(policy);
        await user.click(screen.getByRole('checkbox', { name: 'Budget.pdf' }));
        expect(finance).toBeChecked();
        expect(root).toBeChecked();
        await user.click(screen.getByRole('checkbox', { name: 'Secondary Space' }));
        await user.click(screen.getByRole('button', { name: 'build.applySelection' }));

        const saved = useAssistantStore.getState().assistantState;
        expect(saved.knowledge_space_scopes).toEqual([
            { space_id: 1, type: 'folder', node_id: 11 },
            { space_id: 1, type: 'file', node_id: 12 },
            { space_id: 2, type: 'space' },
        ]);
        expect(saved.knowledge_list?.map((k) => k.id)).toEqual([1, 2]);
        expect(screen.getByText('Primary Space / Finance / Policy')).toBeVisible();
        expect(screen.getByText('Primary Space / Finance / Budget.pdf')).toBeVisible();
        expect(screen.getByText('Secondary Space')).toBeVisible();
    });

    it('searches across spaces with paths to distinguish same-name folders and allows direct selection', async () => {
        api.listSpaces.mockImplementation(async ({ keyword }) => ({
            data: keyword
                ? []
                : [
                      { id: 1, name: 'HQ Space' },
                      { id: 2, name: 'Branch Space' },
                  ],
            next_cursor: null,
        }));
        api.searchSpaceChildren.mockImplementation(async (spaceId: number) => {
            if (spaceId === 1) {
                return {
                    data: [
                        {
                            id: 101,
                            knowledge_id: 1,
                            file_name: 'Policy',
                            file_type: 0,
                            parent_path: [{ id: 10, name: 'Finance' }],
                        },
                    ],
                    page: 1,
                    page_size: 20,
                    has_more: false,
                };
            }
            return {
                data: [
                    {
                        id: 201,
                        knowledge_id: 2,
                        file_name: 'Policy',
                        file_type: 0,
                        parent_path: [{ id: 20, name: 'General' }],
                    },
                ],
                page: 1,
                page_size: 20,
                has_more: false,
            };
        });

        renderSetting();
        const user = userEvent.setup();
        await user.click(screen.getByRole('button', { name: 'build.knowledgeBase' }));
        await user.click(screen.getByRole('combobox'));
        await screen.findByText('HQ Space');

        const searchInput = screen.getByPlaceholderText('build.searchKnowledgeScopePlaceholder');
        fireEvent.change(searchInput, { target: { value: 'Policy' } });

        await waitFor(() =>
            expect(api.searchSpaceChildren).toHaveBeenCalledWith(1, {
                keyword: 'Policy',
                page: 1,
                page_size: 20,
                include_path: true,
            }),
        );
        await screen.findByText('HQ Space / Finance');
        await screen.findByText('Branch Space / General');

        // Select only Finance's Policy, leaving General's Policy unselected.
        await user.click(screen.getByRole('checkbox', { name: 'Policy (HQ Space / Finance)' }));
        await user.click(screen.getByRole('button', { name: 'build.applySelection' }));

        expect(useAssistantStore.getState().assistantState.knowledge_space_scopes).toEqual([
            { space_id: 1, type: 'folder', node_id: 101 },
        ]);
    });

    it('restores previous selection on cancel and shows applied selection on reopen', async () => {
        api.listSpaces.mockResolvedValue({
            data: [
                { id: 1, name: 'Space A' },
                { id: 2, name: 'Space B' },
            ],
            next_cursor: null,
        });

        renderSetting({
            knowledge_list: [{ id: 1, name: 'Space A', type: 3 }],
            knowledge_space_scopes: [{ space_id: 1, type: 'space' }],
        });
        const user = userEvent.setup();
        await user.click(screen.getByRole('button', { name: 'build.knowledgeBase' }));
        await user.click(screen.getByRole('combobox'));
        await screen.findByText('Space B');

        await user.click(screen.getByRole('checkbox', { name: 'Space B' }));
        await user.click(screen.getByRole('button', { name: 'cancel' }));

        expect(useAssistantStore.getState().assistantState.knowledge_space_scopes).toEqual([
            { space_id: 1, type: 'space' },
        ]);

        // Reopen and verify Space B is unchecked while Space A remains checked.
        await user.click(screen.getByRole('combobox'));
        await screen.findByText('Space B');
        expect(screen.getByRole('checkbox', { name: 'Space A' })).toBeChecked();
        expect(screen.getByRole('checkbox', { name: 'Space B' })).not.toBeChecked();
    });

    it('rehydrates saved folder and file scope names on reopen and clears to explicit empty array', async () => {
        renderSetting({
            knowledge_list: [{ id: 1, name: 'Corp Space', type: 3 }],
            knowledge_space_scopes: [
                { space_id: 1, type: 'folder', node_id: 42 },
                { space_id: 1, type: 'file', node_id: 63 },
            ],
        });
        const user = userEvent.setup();
        await user.click(screen.getByRole('button', { name: 'build.knowledgeBase' }));

        await screen.findByText('Corp Space / Documents / HR Policies');
        await screen.findByText('Corp Space / Documents / Handbook.pdf');

        // Removing both scopes yields explicit [] (no spaces).
        const removeButtons = screen.getAllByRole('button', { name: 'delete' });
        await user.click(removeButtons[0]);
        await user.click(screen.getByRole('button', { name: 'delete' }));

        expect(useAssistantStore.getState().assistantState.knowledge_space_scopes).toEqual([]);
        expect(useAssistantStore.getState().assistantState.knowledge_list).toEqual([]);
    });

    it('preserves explicit [] vs legacy null/undefined', () => {
        // Explicit [] means zero spaces even if knowledge_list had legacy rows.
        expect(
            getEffectiveSpaceScopes([{ id: 1, name: 'Old', type: 3 }], []),
        ).toEqual([]);
        // Legacy null/undefined derives whole-space scopes.
        expect(
            getEffectiveSpaceScopes([{ id: 1, name: 'Old', type: 3 }], null),
        ).toEqual([{ space_id: 1, type: 'space' }]);
    });
});
