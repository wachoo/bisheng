import { ApiError } from '@bisheng/api-client';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { SkillFormDrawer } from '@/components/LinSight/skill/SkillFormDrawer';
import { EditableAssetContext } from '@/pages/CompanyBoards/AssetContextFields';

const api = vi.hoisted(() => ({ request: { get: vi.fn(), put: vi.fn() }, updateSkill: vi.fn() }));
vi.mock('@/controllers/request', () => ({ default: api.request, showApiError: vi.fn() }));
vi.mock('@/controllers/API/linsight', () => ({ skillApi: { updateSkillForm: api.updateSkill } }));

const general = { id: 'general', name: 'General' };
const procurement = { id: 'procurement', name: 'Procurement' };
const skill = {
    id: 27, name: 'standards', display_name: 'Standards', description: 'Current description',
    enabled: true, default_checked: false, source: 'manual' as const, preview: 'Current content', source_text: '', files: [],
};

beforeEach(() => {
    vi.resetAllMocks();
    api.request.get.mockResolvedValue({
        year: 2026, default_topic: 'general', topic: 'general', revision: 4,
        topics: [general, procurement], categories: [],
    });
    api.request.put.mockResolvedValue({ revision: 5 });
});
afterEach(cleanup);

async function selectProcurement() {
    const topic = await screen.findByRole('combobox', { name: 'assetContext.topic' });
    expect(topic).toHaveTextContent('General');
    fireEvent.click(topic);
    fireEvent.click(await screen.findByRole('option', { name: 'Procurement' }));
}

it('can edit an existing hosted app topic and reads it again on reopen', async () => {
    const view = render(<EditableAssetContext kind="app" id="84" />);
    await selectProcurement();
    fireEvent.click(screen.getByRole('button', { name: 'save' }));
    await waitFor(() => expect(screen.queryByRole('button', { name: 'save' })).toBeNull());
    expect(api.request.put).toHaveBeenCalledWith('/api/v1/company-boards/asset-context/app%3A84', {
        year: 2026, revision: 4, topic: 'procurement',
    });
    view.unmount();
    api.request.get.mockResolvedValue({
        year: 2026, default_topic: 'general', topic: 'procurement', revision: 5,
        topics: [general, procurement], categories: [],
    });
    render(<EditableAssetContext kind="app" id="84" />);
    expect(await screen.findByRole('combobox', { name: 'assetContext.topic' })).toHaveTextContent('Procurement');
});

it('changes the topic of an existing Skill without replacing the bundle', async () => {
    const onSaved = vi.fn();
    render(<SkillFormDrawer open onOpenChange={vi.fn()} onSaved={onSaved} editing={skill} />);
    await selectProcurement();
    fireEvent.click(screen.getByRole('button', { name: 'skillManage.form.save' }));
    await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
    expect(api.request.put).toHaveBeenCalledWith('/api/v1/company-boards/asset-context/skill%3A27', {
        year: 2026, revision: 4, topic: 'procurement',
    });
    expect(api.updateSkill).not.toHaveBeenCalled();
});

it('keeps the intended topic and refreshes the revision after a conflicting edit', async () => {
    api.request.get.mockResolvedValueOnce({
        year: 2026, default_topic: 'general', topic: 'general', revision: 4, topics: [general, procurement], categories: [],
    }).mockResolvedValueOnce({
        year: 2026, default_topic: 'general', topic: 'general', revision: 5, topics: [general, procurement], categories: [],
    });
    api.request.put.mockRejectedValueOnce(new ApiError({ status_code: 17102 }, { message: 'Conflict' }))
        .mockResolvedValueOnce({ revision: 6 });
    render(<EditableAssetContext kind="app" id="84" />);
    await selectProcurement();
    fireEvent.click(screen.getByRole('button', { name: 'save' }));
    await screen.findByText('assetContext.conflict');
    expect(screen.getByRole('combobox', { name: 'assetContext.topic' })).toHaveTextContent('Procurement');
    fireEvent.click(screen.getByRole('button', { name: 'save' }));
    await waitFor(() => expect(screen.queryByRole('button', { name: 'save' })).toBeNull());
    expect(api.request.put.mock.calls.map(([, payload]) => [payload.revision, payload.topic])).toEqual([
        [4, 'procurement'], [5, 'procurement'],
    ]);
});

it('retries only the Skill topic after its edited details were saved', async () => {
    const onSaved = vi.fn();
    api.request.put.mockRejectedValueOnce(new Error('Temporary failure'));
    render(<SkillFormDrawer open onOpenChange={vi.fn()} onSaved={onSaved} editing={skill} />);
    await selectProcurement();
    fireEvent.change(screen.getByDisplayValue('Standards'), { target: { value: 'New standards' } });
    const save = screen.getByRole('button', { name: 'skillManage.form.save' });
    fireEvent.click(save);
    await screen.findByText('assetContext.editFailed');
    expect(onSaved).not.toHaveBeenCalled();
    fireEvent.click(save);
    await waitFor(() => expect(onSaved).toHaveBeenCalledOnce());
    expect(api.updateSkill).toHaveBeenCalledOnce();
    expect(api.request.put).toHaveBeenCalledTimes(2);
    expect(api.request.get).toHaveBeenCalledOnce();
});
