import { ApiError } from '@bisheng/api-client'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, afterEach, expect, it, vi } from 'vitest'
import { userContext } from '@/contexts/userContext'
import { KnowledgeLibraryDialog } from '@/pages/KnowledgePage/components/KnowledgeLibraryDialog'
import { QaLibraryDialog } from '@/pages/KnowledgePage/components/QaLibraryDialog'
import KnowledgeFile from '@/pages/KnowledgePage/KnowledgeFile'
import KnowledgeQa from '@/pages/KnowledgePage/KnowledgeQa'

const mock = vi.hoisted(() => ({ create: vi.fn(), update: vi.fn(), config: vi.fn(), navigate: vi.fn(), request: { get: vi.fn(), put: vi.fn() } }))
vi.mock('react-i18next', () => {
  const t = (key: string) => key
  return { useTranslation: () => ({ t, i18n: { loadNamespaces: vi.fn() } }) }
})
vi.mock('@/contexts/userContext', async () => ({ userContext: (await import('react')).createContext({ user: {} }) }))
vi.mock('@/controllers/API', () => ({ createFileLib: mock.create, updateKnowledge: mock.update, readFileLibDatabase: vi.fn(), copyLibDatabase: vi.fn(), copyQaDatabase: vi.fn(), deleteFileLib: vi.fn() }))
vi.mock('@/util/hook', () => ({ useInfiniteCursorTable: () => ({ data: [], loading: false, hasMore: false, search: vi.fn(), reload: vi.fn(), loadMore: vi.fn() }) }))
vi.mock('@/components/bs-comp/permission/useResourceActions', () => ({ useLazyResourceActions: () => ({ actions: {}, loading: false, load: vi.fn() }) }))
vi.mock('@/components/bs-comp/permission/PermissionDialog', () => ({ PermissionDialog: () => null }))
vi.mock('@/controllers/API/finetune', () => ({ getKnowledgeModelConfig: mock.config }))
vi.mock('@/controllers/request', () => ({ default: mock.request, showApiError: vi.fn() }))
vi.mock('react-router-dom', () => ({ useNavigate: () => mock.navigate }))
vi.mock('@/pages/ModelPage/manage', () => ({ useModel: () => ({ embeddings: [], isLoading: false }) }))
vi.mock('@/pages/ModelPage/manage/tabs/WorkbenchModel', () => ({ ModelSelect: () => null }))
afterEach(cleanup)
beforeEach(() => {
  vi.resetAllMocks()
  mock.config.mockResolvedValue({ embedding_model_id: 1 })
  mock.create.mockResolvedValue({ id: 1 })
  mock.request.get.mockResolvedValue({
    year: 2026, default_topic: null, topic: null, revision: 4,
    topics: [{ id: 'procurement', name: 'Procurement' }],
    categories: [{ id: 'policies', name: 'Purchasing policies' }],
    knowledge_category_id: null,
  })
  mock.request.put.mockResolvedValue({ revision: 5 })
})

it.each([KnowledgeFile, KnowledgeQa])('exposes creation to a tenant admin without a create menu', Page => {
  const view = render(<userContext.Provider value={{ user: { role: 'user', is_child_admin: true, web_menu: [] } } as never}><Page /></userContext.Provider>)
  expect(screen.getByRole('button', { name: 'create' })).toBeVisible()
  view.rerender(<userContext.Provider value={{ user: { role: 'user', is_child_admin: false, web_menu: [] } } as never}><Page /></userContext.Provider>)
  expect(screen.queryByRole('button', { name: 'create' })).toBeNull()
})

it.each([KnowledgeLibraryDialog, QaLibraryDialog])('fixes expected tenant when opening a new-library form', async Dialog => {
  const props = { datalist: [], open: true, onOpenChange: vi.fn(), onLoadEnd: vi.fn() }
  const view = render(<userContext.Provider value={{ user: { leaf_tenant_id: 60 } } as never}><Dialog {...props} /></userContext.Provider>)
  await waitFor(() => expect(mock.config).toHaveBeenCalled())
  view.rerender(<userContext.Provider value={{ user: { leaf_tenant_id: 61 } } as never}><Dialog {...props} /></userContext.Provider>)
  fireEvent.change(screen.getByPlaceholderText('lib.enterLibraryName'), { target: { value: 'Test library' } })
  fireEvent.click(screen.getByRole('button', { name: /^(finishCreate|completeCreation)$/ }))
  await waitFor(() => expect(mock.create).toHaveBeenCalledWith(expect.objectContaining({ expected_tenant_id: 60 })))
})

it.each([KnowledgeLibraryDialog, QaLibraryDialog])('blocks new-library submission when current membership is unknown', async Dialog => {
  render(<userContext.Provider value={{ user: {} } as never}><Dialog datalist={[]} open onOpenChange={vi.fn()} onLoadEnd={vi.fn()} /></userContext.Provider>)
  await waitFor(() => expect(mock.config).toHaveBeenCalled())
  fireEvent.change(screen.getByPlaceholderText('lib.enterLibraryName'), { target: { value: 'Test library' } })
  fireEvent.click(screen.getByRole('button', { name: /^(finishCreate|completeCreation)$/ }))
  expect(mock.create).not.toHaveBeenCalled()
})

it.each([KnowledgeLibraryDialog, QaLibraryDialog])('creates the library when both board fields are forbidden', async Dialog => {
  mock.request.get.mockRejectedValue(new ApiError({ status_code: 403 }, { message: 'Forbidden' }))
  const onOpenChange = vi.fn()
  render(<userContext.Provider value={{ user: { leaf_tenant_id: 60 } } as never}>
    <Dialog datalist={[]} open onOpenChange={onOpenChange} onLoadEnd={vi.fn()} />
  </userContext.Provider>)
  await waitFor(() => expect(screen.queryByText('assetContext.loading')).not.toBeInTheDocument())
  expect(mock.request.get).toHaveBeenCalledWith('/api/v1/company-boards/asset-context/options', { silent: true })
  expect(screen.queryByRole('combobox', { name: 'assetContext.topic' })).not.toBeInTheDocument()
  expect(screen.queryByRole('combobox', { name: 'assetContext.category' })).not.toBeInTheDocument()
  expect(screen.queryByText('assetContext.loadFailed')).not.toBeInTheDocument()
  fireEvent.change(screen.getByPlaceholderText('lib.enterLibraryName'), { target: { value: 'Procurement standards' } })
  fireEvent.click(screen.getByRole('button', { name: /^(finishCreate|completeCreation)$/ }))
  await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  expect(mock.create).toHaveBeenCalledOnce()
  expect(mock.request.put).not.toHaveBeenCalled()
})

it.each([KnowledgeLibraryDialog, QaLibraryDialog])('shows the server default without requiring a separate write', async Dialog => {
  mock.request.get.mockResolvedValue({
    year: 2026, default_topic: null, topics: [],
    categories: [{ id: 'other', name: '其他' }],
    default_knowledge_category_id: 'other',
  })
  const onOpenChange = vi.fn()
  render(<userContext.Provider value={{ user: { leaf_tenant_id: 60 } } as never}>
    <Dialog datalist={[]} open onOpenChange={onOpenChange} onLoadEnd={vi.fn()} />
  </userContext.Provider>)
  expect(await screen.findByText('其他')).toBeVisible()
  fireEvent.change(screen.getByPlaceholderText('lib.enterLibraryName'), { target: { value: 'Procurement standards' } })
  fireEvent.click(screen.getByRole('button', { name: /^(finishCreate|completeCreation)$/ }))
  await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  expect(mock.create).toHaveBeenCalledOnce()
  expect(mock.request.put).not.toHaveBeenCalled()
})

function forbiddenResponse() {
  return new ApiError(null, { message: 'Forbidden', response: { status: 403, data: null } })
}

it('edits library details when the asset context responds with HTTP 403', async () => {
  mock.request.get.mockRejectedValue(forbiddenResponse())
  const onLoadEnd = vi.fn()
  render(<KnowledgeLibraryDialog datalist={[]} open mode="edit" currentLib={{ id: 23, name: 'Library', model: 1 }} onOpenChange={vi.fn()} onLoadEnd={onLoadEnd} />)
  await waitFor(() => expect(screen.queryByText('assetContext.loading')).not.toBeInTheDocument())
  expect(screen.queryByRole('combobox', { name: 'assetContext.topic' })).not.toBeInTheDocument()
  expect(screen.queryByRole('combobox', { name: 'assetContext.category' })).not.toBeInTheDocument()
  fireEvent.change(screen.getByDisplayValue('Library'), { target: { value: 'Procurement standards' } })
  fireEvent.click(screen.getByRole('button', { name: 'confirm' }))
  await waitFor(() => expect(onLoadEnd).toHaveBeenCalledOnce())
  expect(mock.update).toHaveBeenCalledOnce()
  expect(mock.request.put).not.toHaveBeenCalled()
})

it('finishes creating a library when the selected classification can no longer be written', async () => {
  mock.request.put.mockRejectedValue(forbiddenResponse())
  const onOpenChange = vi.fn()
  render(<userContext.Provider value={{ user: { leaf_tenant_id: 60 } } as never}>
    <KnowledgeLibraryDialog datalist={[]} open onOpenChange={onOpenChange} onLoadEnd={vi.fn()} />
  </userContext.Provider>)
  fireEvent.click(await screen.findByRole('combobox', { name: 'assetContext.category' }))
  fireEvent.click(await screen.findByRole('option', { name: 'Purchasing policies' }))
  fireEvent.change(screen.getByPlaceholderText('lib.enterLibraryName'), { target: { value: 'Procurement standards' } })
  fireEvent.click(screen.getByRole('button', { name: 'finishCreate' }))
  await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  expect(mock.create).toHaveBeenCalledOnce()
  expect(mock.request.put).toHaveBeenCalledOnce()
})

it.each([KnowledgeLibraryDialog, QaLibraryDialog])('edits both board fields on an existing library with an unavailable embedding model', async Dialog => {
  mock.update.mockRejectedValue(new Error('Embedding model is unavailable'))
  const onLoadEnd = vi.fn()
  render(<Dialog datalist={[]} open mode="edit" currentLib={{ id: 23, name: 'Library', model: 99 }} onOpenChange={vi.fn()} onLoadEnd={onLoadEnd} />)
  await screen.findByDisplayValue('Library')
  const topic = await screen.findByRole('combobox', { name: 'assetContext.topic' })
  expect(topic).toHaveTextContent('assetContext.unassignedTopic')
  fireEvent.click(topic)
  fireEvent.click(await screen.findByRole('option', { name: 'Procurement' }))
  fireEvent.click(screen.getByRole('combobox', { name: 'assetContext.category' }))
  fireEvent.click(await screen.findByRole('option', { name: 'Purchasing policies' }))
  fireEvent.click(screen.getByRole('button', { name: 'confirm' }))
  await waitFor(() => expect(onLoadEnd).toHaveBeenCalledOnce())
  expect(mock.request.get).toHaveBeenCalledWith('/api/v1/company-boards/asset-context/knowledge%3A23', { silent: true })
  expect(mock.request.put).toHaveBeenCalledWith('/api/v1/company-boards/asset-context/knowledge%3A23', {
    year: 2026, revision: 4, topic: 'procurement', knowledge_category_id: 'policies',
  })
  expect(mock.update).not.toHaveBeenCalled()
})

it.each([KnowledgeLibraryDialog, QaLibraryDialog])('saves a business category while the library topic is unassigned', async Dialog => {
  const onLoadEnd = vi.fn()
  render(<Dialog datalist={[]} open mode="edit" currentLib={{ id: 23, name: 'Library' }} onOpenChange={vi.fn()} onLoadEnd={onLoadEnd} />)
  await screen.findByDisplayValue('Library')
  fireEvent.click(await screen.findByRole('combobox', { name: 'assetContext.category' }))
  fireEvent.click(await screen.findByRole('option', { name: 'Purchasing policies' }))
  fireEvent.click(screen.getByRole('button', { name: 'confirm' }))
  await waitFor(() => expect(onLoadEnd).toHaveBeenCalledOnce())
  expect(mock.request.put).toHaveBeenCalledWith('/api/v1/company-boards/asset-context/knowledge%3A23', {
    year: 2026, revision: 4, topic: '', knowledge_category_id: 'policies',
  })
})

it.each([KnowledgeLibraryDialog, QaLibraryDialog])('retries only the category after the library details were saved', async Dialog => {
  mock.request.put.mockRejectedValueOnce(new Error('Temporary failure'))
  const onLoadEnd = vi.fn()
  render(<Dialog datalist={[]} open mode="edit" currentLib={{ id: 23, name: 'Library', model: 99 }} onOpenChange={vi.fn()} onLoadEnd={onLoadEnd} />)
  fireEvent.change(await screen.findByDisplayValue('Library'), { target: { value: 'New library name' } })
  fireEvent.click(await screen.findByRole('combobox', { name: 'assetContext.category' }))
  fireEvent.click(await screen.findByRole('option', { name: 'Purchasing policies' }))
  const save = screen.getByRole('button', { name: 'confirm' })
  fireEvent.click(save)
  await screen.findByText('assetContext.editFailed')
  expect(onLoadEnd).not.toHaveBeenCalled()
  fireEvent.click(save)
  await waitFor(() => expect(onLoadEnd).toHaveBeenCalledOnce())
  expect(mock.update).toHaveBeenCalledOnce()
  expect(mock.request.put).toHaveBeenCalledTimes(2)
  expect(mock.request.get).toHaveBeenCalledOnce()
})
