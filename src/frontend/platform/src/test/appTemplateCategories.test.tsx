import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import AppTempSheet from '@/components/bs-comp/sheets/AppTempSheet';
import { readTempsDatabase } from '@/controllers/API';
import { AppType } from '@/types/app';

vi.mock('@/controllers/API', () => ({
    readTempsDatabase: vi.fn(async (type: AppType) =>
        type === AppType.ASSISTANT ? [{ id: 205, name: 'Shared template' }] : []),
}));
vi.mock('@/components/bs-comp/cardComponent', () => ({
    default: ({ title, onClick }: { title: string; onClick: () => void }) =>
        <button onClick={onClick}>{title}</button>,
}));
vi.mock('@/components/bs-comp/cardComponent/avatar', () => ({ default: () => null }));
afterEach(cleanup);

it('shows both assistant categories over the same visible catalog and forwards the selected driver', async () => {
    const select = vi.fn();
    render(<AppTempSheet onSelect={select}><button>Open templates</button></AppTempSheet>);
    fireEvent.click(screen.getByText('Open templates'));
    const categories = screen.getAllByRole('button', { pressed: false });
    expect(categories.map(el => el.textContent)).toEqual(['assistant', 'assistantV2']);
    fireEvent.click(categories[0]);
    await screen.findByText('Shared template');
    fireEvent.click(categories[1]);
    fireEvent.click(screen.getByText('Shared template'));
    expect(select).toHaveBeenCalledWith(AppType.ASSISTANT, 205, 'workstation');
    expect(vi.mocked(readTempsDatabase).mock.calls.map(([type]) => type)).toEqual([AppType.FLOW, AppType.ASSISTANT]);

    fireEvent.click(screen.getByText('Open templates'));
    fireEvent.click(screen.getByRole('button', { name: /^assistant$/ }));
    fireEvent.click(screen.getByText('customAssistant'));
    expect(select).toHaveBeenLastCalledWith(AppType.ASSISTANT, undefined, 'legacy');
});
