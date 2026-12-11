import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import Apps from '@/pages/BuildPage/apps';
import { AppNumType } from '@/types/app';

const api = vi.hoisted(() => ({
    get: vi.fn(), put: vi.fn(), patch: vi.fn(), error: vi.fn(), upload: vi.fn(),
    i18n: { t: (key: string) => key, loadNamespaces: vi.fn() },
}));
vi.mock('@/controllers/request', () => ({
    default: { get: api.get, put: api.put, patch: api.patch },
    handleUiRequest: (handler: unknown) => handler, showApiError: api.error,
}));
vi.mock('react-i18next', () => ({
    useTranslation: () => ({ t: api.i18n.t, i18n: api.i18n }),
    initReactI18next: { type: '3rdParty', init: vi.fn() },
}));
vi.mock('@/contexts/locationContext', async () => ({
    locationContext: (await import('react')).createContext({ appConfig: { appRuntimeEnabled: true, isPro: false } }),
}));
vi.mock('@/contexts/userContext', async () => ({
    userContext: (await import('react')).createContext({ user: { user_id: 7, role: 'user', web_menu: [] } }),
}));
vi.mock('@/components/bs-comp/permission/useResourceActions', async original => ({
    ...await original<typeof import('@/components/bs-comp/permission/useResourceActions')>(),
    useLazyResourceActions: (type: string) => ({
        actions: { shared: type === "workflow" ? [] : ["edit"] },
        loading: {},
        errors: {},
        load: vi.fn().mockResolvedValue({ actions: type === "workflow" ? [] : ["edit"], hasError: false }),
    }),
}));
vi.mock('@/pages/BuildPage/hook', () => ({
    useCreateTemp: () => ({ open: false, flowRef: { current: null } }),
    useQueryLabels: () => ({ selectLabel: { value: -1 }, filteredOptions: [], allOptions: [] }),
}));
vi.mock('@/pages/BuildPage/CreateTemp', () => ({ default: () => null }));
vi.mock('@/components/bs-comp/cardComponent/LabelShow', () => ({ default: () => null }));
vi.mock('@/modals/UploadModal/upload', () => ({ uploadFileWithProgress: api.upload }));

const shared = { id: 'shared', description: 'Original description', status: 1, logo: '/preview/old.png', tags: [] };
const assistant = { ...shared, name: 'Assistant', flow_type: AppNumType.ASSISTANT };
const hosted = { ...shared, name: 'Hosted', flow_type: AppNumType.HOSTED_APP, status: 2, allowed_actions: ['edit'] };
const workflow = { ...shared, name: 'Workflow', flow_type: AppNumType.FLOW };
const context = { year: 2026, revision: 4, topic: 'general', categories: [],
    topics: [{ id: 'general', name: 'General' }, { id: 'research', name: 'Research' }] };

beforeEach(() => {
    vi.clearAllMocks();
    api.patch.mockResolvedValue({});
    api.put.mockResolvedValue({ revision: 5 });
});
afterEach(cleanup);

function renderApps(rows: object[]) {
    api.get.mockImplementation(async (url: string) => {
        if (url.startsWith('/api/v1/workflow/list?')) return { data: rows, has_more: false };
        if (url.startsWith('/api/v1/company-boards/asset-context/')) return context;
        if (url.endsWith('/versions')) return { data: [] };
        throw new Error('Unexpected GET ' + url);
    });
    render(<MemoryRouter><Apps /></MemoryRouter>);
}

async function card(name: string) {
    const title = await screen.findByRole('heading', { name });
    return within(title.closest<HTMLElement>('.group')!);
}

async function openBasicInfo(name: string) {
    const user = userEvent.setup();
    await user.click((await card(name)).getByRole('button', { name: 'more' }));
    await user.click(await screen.findByRole('menuitem', { name: 'editBasicInfo' }));
    return user;
}

it.each(['legacy', 'workstation'])('edits the %s assistant description without sending prompts or a signed logo', async driver => {
    renderApps([{ ...assistant, runtime_driver: driver }, workflow]);
    await userEvent.click((await card('Workflow')).getByRole('button', { name: 'more' }));
    expect(screen.queryByRole('menuitem', { name: 'editBasicInfo' })).not.toBeInTheDocument();
    await userEvent.keyboard('{Escape}');
    await openBasicInfo('Assistant');
    fireEvent.change(screen.getByRole('textbox', { name: 'description' }), { target: { value: 'New description' } });
    fireEvent.click(screen.getByRole('button', { name: 'save' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(api.patch.mock.calls).toEqual([['/api/v1/assistant/shared/basic-info', { name: 'Assistant', desc: 'New description' }]]);
    expect(api.put).not.toHaveBeenCalled();
    expect((await card('Assistant')).getByText('New description')).toBeVisible();
    expect((await card('Assistant')).getByRole('img')).toHaveAttribute('src', '/preview/old.png');
    expect((await card('Workflow')).getByText('Original description')).toBeVisible();
});

it('changes an online hosted app and retries only its topic after a partial save', async () => {
    renderApps([hosted, assistant]);
    api.put.mockRejectedValueOnce(new Error('temporary error'));
    api.upload.mockResolvedValue({ relative_path: 'icons/new.png', file_path: '/preview/new.png' });
    const user = await openBasicInfo('Hosted');
    const name = 'N'.repeat(128);
    const nameInput = screen.getByRole('textbox', { name: /appName/ });
    fireEvent.change(nameInput, { target: { value: name + 'x' } });
    expect(screen.getByRole('button', { name: 'save' })).toBeDisabled();
    fireEvent.change(nameInput, { target: { value: name } });
    expect(screen.getByRole('button', { name: 'save' })).toBeEnabled();
    await user.upload(screen.getByLabelText('appAvatar'), new File(['icon'], 'icon.png', { type: 'image/png' }));
    await user.click(await screen.findByRole('combobox', { name: 'assetContext.topic' }));
    await user.click(screen.getByRole('option', { name: 'Research' }));
    await user.click(screen.getByRole('button', { name: 'save' }));
    await screen.findByRole('alert');
    await user.click(screen.getByRole('button', { name: 'save' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(api.patch.mock.calls).toEqual([['/api/v1/apps/shared', { name, description: 'Original description', logo: 'icons/new.png' }]]);
    expect(api.put.mock.calls).toEqual(Array(2).fill(['/api/v1/company-boards/asset-context/app%3Ashared',
        { year: 2026, revision: 4, topic: 'research' }]));
    expect((await card(name)).getByRole('img')).toHaveAttribute('src', '/preview/new.png');
    expect((await card('Assistant')).getByRole('img')).toHaveAttribute('src', '/preview/old.png');
});

it('hides hosted basic info without the hosted edit action even when the resource permission lookup grants edit', async () => {
    renderApps([{ ...hosted, allowed_actions: ['use'] }]);
    await userEvent.click((await card('Hosted')).getByRole('button', { name: 'more' }));
    expect(screen.queryByRole('menuitem', { name: 'editBasicInfo' })).not.toBeInTheDocument();
});
