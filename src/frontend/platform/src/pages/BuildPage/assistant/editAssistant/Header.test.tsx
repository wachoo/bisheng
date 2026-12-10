import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, expect, it, vi } from 'vitest'
import Header from './Header'

const mock = vi.hoisted(() => ({ dispatch: vi.fn(), request: { get: vi.fn(), put: vi.fn() } }))
vi.mock('@/store/assistantStore', () => ({ useAssistantStore: () => ({ assistantState: { id: 'fixture', name: 'Assistant', desc: null, status: 0 }, dispatchAssistant: mock.dispatch }) }))
vi.mock('@/components/bs-comp/permission/useResourceActions', () => ({ useResourceActions: () => ({ actions: {} }), hasResourceAction: () => false }))
vi.mock('@/components/bs-comp/permission/PermissionDialog', () => ({ PermissionDialog: () => null }))
vi.mock('@/components/bs-comp/cardComponent/avatar', () => ({ default: () => null }))
vi.mock('@/components/bs-ui/input/avator', () => ({ default: () => null }))
vi.mock('@/modals/UploadModal/upload', () => ({ uploadFileWithProgress: vi.fn() }))
vi.mock('@/controllers/request', () => ({ default: mock.request, showApiError: vi.fn() }))
afterEach(() => { cleanup(); vi.clearAllMocks() })
it('switches assistant editor and publishing views through the existing callback', () => {
    const onTabChange = vi.fn()
    render(<MemoryRouter><Header loca={{}} canEdit onSave={vi.fn()} onLine={vi.fn()} onTabChange={onTabChange} /></MemoryRouter>)
    fireEvent.mouseDown(screen.getByRole('tab', { name: 'api.externalPublishing' }), { button: 0, ctrlKey: false })
    expect(onTabChange).toHaveBeenLastCalledWith('api')
    fireEvent.mouseDown(screen.getByRole('tab', { name: 'api.assistantOrchestration' }), { button: 0, ctrlKey: false })
    expect(onTabChange).toHaveBeenLastCalledWith('edit')
})
it('keeps external publishing unavailable to read-only editors', () => {
    render(<MemoryRouter><Header loca={{}} canEdit={false} onSave={vi.fn()} onLine={vi.fn()} onTabChange={vi.fn()} /></MemoryRouter>)
    expect(screen.queryByText('api.externalPublishing')).not.toBeInTheDocument()
    expect(screen.getByText('api.assistantOrchestration')).toBeInTheDocument()
})

it('changes an existing assistant topic from the edit action without saving assistant configuration', async () => {
    mock.request.get.mockResolvedValue({
        year: 2026, revision: 2, default_topic: 'general', topic: 'general', categories: [],
        topics: [{ id: 'general', name: 'General' }, { id: 'procurement', name: 'Procurement' }],
    })
    mock.request.put.mockResolvedValue({ revision: 3 })
    const saveAssistant = vi.fn()
    render(<MemoryRouter><Header loca={{}} canEdit onSave={saveAssistant} onLine={vi.fn()} onTabChange={vi.fn()} /></MemoryRouter>)
    fireEvent.click(screen.getByRole('button', { name: 'build.editAssistant' }))
    const topic = await screen.findByRole('combobox', { name: 'assetContext.topic' })
    expect(topic).toHaveTextContent('General')
    fireEvent.click(topic)
    fireEvent.click(await screen.findByRole('option', { name: 'Procurement' }))
    fireEvent.click(screen.getByRole('button', { name: 'build.confirm' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(mock.request.put).toHaveBeenCalledWith('/api/v1/company-boards/asset-context/assistant%3Afixture', {
        year: 2026, revision: 2, topic: 'procurement',
    })
    expect(mock.dispatch).not.toHaveBeenCalled()
    expect(saveAssistant).not.toHaveBeenCalled()
})
