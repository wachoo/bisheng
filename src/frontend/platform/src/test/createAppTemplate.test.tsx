import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { createRef, type ComponentRef } from 'react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import CreateApp from '@/pages/BuildPage/CreateApp';
import { AppType } from '@/types/app';
import type { AssistantRuntimeDriver } from '@/types/assistant';

const api = vi.hoisted(() => ({
    list: vi.fn(), create: vi.fn(), save: vi.fn(), navigate: vi.fn(), error: vi.fn(),
    board: { get: vi.fn(), put: vi.fn() },
}));
vi.mock('@/contexts/locationContext', async () => ({ locationContext: (await import('react')).createContext({ appConfig: { isPro: false } }) }));
vi.mock('@/controllers/API', () => ({ readTempsDatabase: api.list }));
vi.mock('@/controllers/API/assistant', () => ({ createAssistantsApi: api.create, saveAssistanttApi: api.save }));
vi.mock('@/controllers/API/workflow', () => ({ copyReportTemplate: vi.fn(), createWorkflowApi: vi.fn() }));
vi.mock('@/controllers/API/finetune', () => ({ getAssistantModelConfig: vi.fn(), getLlmDefaultModel: vi.fn() }));
vi.mock('@/controllers/request', () => ({ default: api.board, showApiError: api.error }));
vi.mock('react-router-dom', () => ({ useNavigate: () => api.navigate }));
vi.mock('@/components/Pro/security/AssistantSetting', () => ({ default: () => null }));
vi.mock('@/components/bs-comp/cardComponent/avatar', () => ({ default: () => null }));
vi.mock('@/components/bs-ui/input/avator', () => ({ default: () => null }));
vi.mock('@/modals/UploadModal/upload', () => ({ uploadFileWithProgress: vi.fn() }));
vi.mock('@/components/bs-ui/utils', async (original) => ({
    ...await original<typeof import('@/components/bs-ui/utils')>(), generateUUID: () => 'fixed',
}));

beforeEach(() => {
    vi.clearAllMocks();
    api.create.mockResolvedValue({ id: 'created', model_name: 'default' });
    api.save.mockResolvedValue({});
});
afterEach(cleanup);

function renderModal(driver: AssistantRuntimeDriver = 'legacy', templateId: number | null = 205) {
    const ref = createRef<ComponentRef<typeof CreateApp>>();
    render(<CreateApp ref={ref} />);
    act(() => { ref.current!.open(AppType.ASSISTANT, templateId ?? undefined, driver); });
}

it.each([
    ['legacy', null], ['workstation', null], ['legacy', 205], ['workstation', 205],
] as const)('retains the %s driver and retries only board metadata (template %s)', async (driver, templateId) => {
    api.list.mockResolvedValue([{ id: 205, name: 'Shared', data: { prompt: 'Template instructions' } }]);
    api.board.get.mockResolvedValue({
        year: 2026, default_topic: 'general', revision: 0, categories: [],
        topics: [{ id: 'general', name: 'General' }, { id: 'research', name: 'Research' }],
    });
    api.board.put.mockRejectedValueOnce(new Error('Board save failed')).mockResolvedValueOnce({ revision: 1 });
    renderModal(driver, templateId);
    if (templateId) await screen.findByDisplayValue('Shared-fixed');
    else fireEvent.change(screen.getByRole('textbox', { name: /build_assistantName/ }), { target: { value: 'Blank' } });
    fireEvent.click(await screen.findByRole('combobox', { name: 'assetContext.topic' }));
    fireEvent.click(await screen.findByRole('option', { name: 'Research' }));
    const submit = screen.getByRole('button', { name: 'create' });
    fireEvent.click(submit);
    await screen.findByRole('alert');
    expect(api.navigate).not.toHaveBeenCalled();
    fireEvent.click(submit);
    await waitFor(() => expect(api.navigate).toHaveBeenCalledWith('/assistant/created'));
    expect(api.create).toHaveBeenCalledTimes(1);
    expect(api.create).toHaveBeenCalledWith(templateId ? 'Shared-fixed' : 'Blank', '', '', driver);
    expect(api.save).toHaveBeenCalledTimes(templateId ? 1 : 0);
    expect(api.board.put.mock.calls).toEqual(Array(2).fill([
        '/api/v1/company-boards/asset-context/assistant%3Acreated',
        { year: 2026, topic: 'research', revision: 0 },
    ]));
});

it('changes the topic of a published workflow that cannot save changes to its details', async () => {
    api.board.get.mockResolvedValue({
        year: 2026, default_topic: 'general', topic: 'general', revision: 4, categories: [],
        topics: [{ id: 'general', name: 'General' }, { id: 'research', name: 'Research' }],
    });
    api.board.put.mockResolvedValue({ revision: 5 });
    const onSave = vi.fn().mockRejectedValue(new Error('Workflow is online'));
    const ref = createRef<ComponentRef<typeof CreateApp>>();
    render(<CreateApp ref={ref} onSave={onSave} />);
    act(() => { ref.current!.edit(AppType.FLOW, { id: 'existing', name: 'Workflow', description: '', logo: '' }); });
    const topic = await screen.findByRole('combobox', { name: 'assetContext.topic' });
    expect(topic).toHaveTextContent('General');
    fireEvent.click(topic);
    fireEvent.click(await screen.findByRole('option', { name: 'Research' }));
    fireEvent.click(screen.getByRole('button', { name: 'save' }));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(api.board.put).toHaveBeenCalledWith('/api/v1/company-boards/asset-context/flow%3Aexisting', {
        year: 2026, revision: 4, topic: 'research',
    });
    expect(onSave).not.toHaveBeenCalled();
});

it.each(['legacy', 'workstation'] as const)('creates a %s assistant from the same template regardless of the source driver', async driver => {
    api.list.mockResolvedValue([{ id: 205, name: 'Template', description: 'Description', data: { prompt: 'Instructions', runtime_driver: 'legacy' } }]);
    renderModal(driver);
    await screen.findByDisplayValue('Template-fixed');
    expect(api.list).toHaveBeenCalledWith(AppType.ASSISTANT, 205);
    fireEvent.click(screen.getByRole('button', { name: 'create' }));
    await waitFor(() => expect(api.navigate).toHaveBeenCalledWith('/assistant/created'));
    expect(api.create).toHaveBeenCalledWith('Template-fixed', '', '', driver);
    expect(api.save).toHaveBeenCalledWith(expect.objectContaining({ id: 'created', prompt: 'Instructions' }));
});

it('creates a blank workstation assistant through the normal assistant form', async () => {
    renderModal('workstation', null);
    fireEvent.change(screen.getByRole('textbox', { name: /build_assistantName/ }), { target: { value: 'Blank 2.0' } });
    fireEvent.click(screen.getByRole('button', { name: 'create' }));
    await waitFor(() => expect(api.navigate).toHaveBeenCalledWith('/assistant/created'));
    expect(api.list).not.toHaveBeenCalled();
    expect(api.create).toHaveBeenCalledWith('Blank 2.0', '', '', 'workstation');
});

it('cannot create a blank application while its selected template is still loading', async () => {
    api.list.mockImplementationOnce(() => new Promise(() => {}));
    renderModal();
    fireEvent.change(screen.getByRole('textbox', { name: /build_assistantName/ }), { target: { value: 'Typed name' } });
    fireEvent.click(screen.getByRole('button', { name: 'create' }));
    expect(api.create).not.toHaveBeenCalled();
});

it('discards an outstanding template detail response after switching tenants', async () => {
    let resolve!: (value: unknown) => void;
    api.list.mockImplementationOnce(() => new Promise(done => { resolve = done; }));
    renderModal();
    act(() => { window.dispatchEvent(new Event('bisheng:management-scope-changed')); });
    await act(async () => { resolve([{ id: 205, name: 'Old tenant', data: { prompt: 'Old' } }]); });
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue('Old tenant-fixed')).not.toBeInTheDocument();
    expect(api.create).not.toHaveBeenCalled();
});
