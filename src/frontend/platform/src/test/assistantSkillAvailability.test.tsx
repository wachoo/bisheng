import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import Setting from '@/pages/BuildPage/assistant/editAssistant/Setting';
import { useAssistantStore } from '@/store/assistantStore';
import type { AssistantRuntimeDriver } from '@/types/assistant';

vi.mock('@/contexts/locationContext', async () => ({ locationContext: (await import('react')).createContext({ appConfig: { isPro: false } }) }));
vi.mock('@/components/Pro/security/AssistantSetting', () => ({ default: () => null }));
vi.mock('@/components/bs-comp/selectComponent/knowledge', () => ({ default: () => null }));
vi.mock('@/pages/BuildPage/assistant/editAssistant/ModelSelect', () => ({ default: () => null }));
vi.mock('@/components/bs-comp/sheets/ToolsSheet', () => ({
    default: ({ onAddSkill }: { onAddSkill?: (id: number) => void }) => <span>{onAddSkill ? 'tools and skills' : 'tools only'}</span>,
}));
const query = vi.hoisted(() => vi.fn(() => ({ data: [] })));
vi.mock('@tanstack/react-query', async original => ({ ...await original<typeof import('@tanstack/react-query')>(), useQuery: query }));
afterEach(() => { cleanup(); useAssistantStore.getState().destroy(); vi.clearAllMocks(); });

function openSettings(driver?: AssistantRuntimeDriver, ids?: number[]) {
    const state = useAssistantStore.getState();
    state.setAssistantDetail({ ...state.assistantState, runtime_driver: driver, skill_ids: ids });
    render(<Setting />);
}

it('preserves the original picker and skips the enterprise catalog for a legacy assistant', () => {
    openSettings();
    expect(screen.getByText('tools only')).toBeVisible();
    expect(query).toHaveBeenCalledWith(expect.any(Array), expect.any(Function), expect.objectContaining({ enabled: false }));
});

it('enables enterprise skills for a new workstation assistant', () => {
    openSettings('workstation', []);
    expect(screen.getByText('tools and skills')).toBeVisible();
    expect(query).toHaveBeenCalledWith(expect.any(Array), expect.any(Function), expect.objectContaining({ enabled: true }));
});

it('allows replacing the last binding on a historical assistant before saving', () => {
    openSettings('legacy', [12]);
    act(() => useAssistantStore.getState().dispatchAssistant('setting', { skill_ids: [] }));
    expect(screen.getByText('tools and skills')).toBeVisible();
});
