import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { FileType, getSpaceChildrenApi, searchSpaceChildrenApi } from '~/api/knowledge';
import { KnowledgeSpaceDialog } from './KnowledgeSpaceDialog';

const spaces = [{ id: '1', name: 'Policy' }, { id: '2', name: 'Product' }];
const sharedSpace = { id: '48', name: 'Shared draft' };
const hiddenCatalogSpace = { id: '99', name: 'Unlisted space' };
let mockError = false;
let mockRevoked = false;
let mockVisibleSpaces = spaces;
let mockHasMore = false;
const mockLoadMore = jest.fn();
const mockRetry = jest.fn();

jest.mock('~/api/knowledge', () => ({
  FileType: { FOLDER: 'folder', PDF: 'pdf' },
  getSpaceChildrenApi: jest.fn(),
  searchSpaceChildrenApi: jest.fn(),
}));

jest.mock('~/hooks/useVisibleKnowledgeSpaces', () => ({
  useVisibleKnowledgeSpaces: ({ keyword }) => ({
    spaces: mockVisibleSpaces.filter(item => item.name.toLowerCase().includes(keyword.toLowerCase())),
    isFetching: false, isError: mockError, hasMore: mockHasMore, retry: mockRetry, loadMore: mockLoadMore,
  }),
}));
jest.mock('~/hooks/useKnowledgeSpaceAccess', () => ({
  useKnowledgeSpaceAccess: (selection) => ({
    available: mockRevoked ? selection.filter((item) => item.id !== '14') : selection,
    message: mockRevoked ? 'knowledgeAccess.revoked' : '', checking: false, failed: false,
  }),
}));
jest.mock('~/hooks', () => ({
  useLocalize: () => (key: string, args?: { count?: number; name?: string }) => {
    if (args?.count !== undefined) return `${key}:${args.count}`;
    if (args?.name !== undefined) return `${key}:${args.name}`;
    return key;
  },
  useCategorizedKnowledgeSpaces: () => ({ groups: [
    { key: 'created', label: 'Mine', spaces: [spaces[0], spaces[1], hiddenCatalogSpace] },
    { key: 'joined', label: 'Joined', spaces: [spaces[1]] },
  ] }),
}));
jest.mock('@bisheng/ui', () => ({
  Modal: ({ children, footer, onOpenChange }) => <div role="dialog" onKeyDown={(event) => { if (event.key === 'Escape') onOpenChange(false); }}>{children}{footer}</div>,
  SearchInput: (props) => <input {...props} />,
  Button: ({ color, variant, ...props }) => { void color; void variant; return <button {...props} />; },
  Checkbox: ({ onCheckedChange, ...props }) => <input type="checkbox" {...props} onChange={onCheckedChange} />,
}));
const original = [{ id: 'org', name: 'Enterprise', type: 'org' as const }, { id: '1', name: 'Policy', type: 'space' as const }];
beforeEach(() => {
  mockRevoked = false;
  mockError = false;
  mockHasMore = false;
  mockVisibleSpaces = spaces;
  mockRetry.mockClear();
  mockLoadMore.mockClear();
  jest.mocked(getSpaceChildrenApi).mockReset().mockResolvedValue({ data: [], page_size: 100, has_more: false, next_cursor: null });
  jest.mocked(searchSpaceChildrenApi).mockReset().mockResolvedValue({ data: [], has_more: false });
});

test('selection is a draft across search and commits once, preserving organization knowledge', async () => {
  const onConfirm = jest.fn(); const onClose = jest.fn();
  render(<KnowledgeSpaceDialog value={original} onConfirm={onConfirm} onClose={onClose} />);
  fireEvent.click(screen.getByRole('checkbox', { name: 'Product' }));
  expect(onConfirm).not.toHaveBeenCalled();
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Policy' } });
  await waitFor(() => expect(screen.queryByRole('checkbox', { name: 'Product' })).toBeNull());
  fireEvent.click(screen.getByRole('checkbox', { name: 'Policy' }));
  fireEvent.click(screen.getByText('dshChat.confirmKnowledge'));
  expect(onConfirm).toHaveBeenCalledWith([original[0], { id: '2', name: 'Product', type: 'space' }]);
  expect(onClose).toHaveBeenCalledTimes(1);
});

test('select all toggles only filtered spaces and retains other selections', async () => {
  const onConfirm = jest.fn();
  render(<KnowledgeSpaceDialog value={original} onConfirm={onConfirm} onClose={jest.fn()} />);
  const all = screen.getByRole('checkbox', { name: 'workstation.messageExport.selectAll' });
  fireEvent.click(all);
  expect(screen.getByText('dshChat.selectedKnowledge:2')).toBeInTheDocument();
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Product' } });
  await waitFor(() => expect(screen.queryByRole('checkbox', { name: 'Policy' })).toBeNull());
  fireEvent.click(all);
  expect(screen.getByText('dshChat.selectedKnowledge:1')).toBeInTheDocument();
  fireEvent.click(screen.getByText('dshChat.confirmKnowledge'));
  expect(onConfirm).toHaveBeenCalledWith(original);
});

test('bulk selection respects the remaining capacity', () => {
  const value = Array.from({ length: 49 }, (_, i) => ({ id: String(i + 3), name: String(i), type: 'space' as const }));
  render(<KnowledgeSpaceDialog value={value} onConfirm={jest.fn()} onClose={jest.fn()} />);
  fireEvent.click(screen.getByRole('checkbox', { name: 'workstation.messageExport.selectAll' }));
  expect(screen.getByText('dshChat.selectedKnowledge:50')).toBeInTheDocument();
  expect(screen.getByRole('checkbox', { name: 'Product' })).toBeDisabled();
});

test.each(['cancel', 'escape'])('%s discards pending changes', (exit) => {
  const onConfirm = jest.fn(); const onClose = jest.fn();
  render(<KnowledgeSpaceDialog value={original} onConfirm={onConfirm} onClose={onClose} />);
  fireEvent.click(screen.getByRole('checkbox', { name: 'Product' }));
  if (exit === 'cancel') fireEvent.click(screen.getByText('com_ui_cancel'));
  else fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
  expect(onConfirm).not.toHaveBeenCalled(); expect(onClose).toHaveBeenCalledTimes(1);
});

test('loading failures offer retry and prevent applying an incomplete result', () => {
  mockError = true;
  render(<KnowledgeSpaceDialog value={original} onConfirm={jest.fn()} onClose={jest.fn()} />);
  expect(screen.getByRole('alert')).toBeInTheDocument();
  expect(screen.getByText('dshChat.confirmKnowledge')).toBeDisabled();
  fireEvent.click(screen.getByText('dshChat.retryKnowledge'));
  expect(mockRetry).toHaveBeenCalledTimes(1);
});

test('selection limit prevents adding more spaces', () => {
  const value = Array.from({ length: 50 }, (_, index) => ({ id: String(index + 3), name: String(index), type: 'space' as const }));
  render(<KnowledgeSpaceDialog value={value} onConfirm={jest.fn()} onClose={jest.fn()} />);
  expect(screen.getByRole('checkbox', { name: 'Product' })).toBeDisabled();
});

test('a restored selection above the limit can be reduced before confirmation', () => {
  const value = Array.from({ length: 51 }, (_, index) => ({
    id: String(index + 3), name: `Saved space ${index + 1}`, type: 'space' as const,
  }));
  render(<KnowledgeSpaceDialog value={value} onConfirm={jest.fn()} onClose={jest.fn()} />);
  const confirm = screen.getByRole('button', { name: 'dshChat.confirmKnowledge' });
  expect(confirm).toBeDisabled();
  fireEvent.click(screen.getByRole('checkbox', { name: 'Saved space 51' }));
  expect(confirm).toBeEnabled();
});


test('revoked draft counts zero and confirmation explicitly removes the old binding', () => {
  mockRevoked = true;
  const onConfirm = jest.fn();
  render(<KnowledgeSpaceDialog value={[{ id: '14', name: 'Exited space', type: 'space' }]}
    onConfirm={onConfirm} onClose={jest.fn()} />);
  expect(screen.getByText('dshChat.selectedKnowledge:0')).toBeInTheDocument();
  expect(screen.getByText('knowledgeAccess.revoked')).toBeInTheDocument();
  fireEvent.click(screen.getByText('dshChat.confirmKnowledge'));
  expect(onConfirm).toHaveBeenCalledWith([]);
});

test('groups only visible spaces and supports selecting a shared draft outside the original categories', () => {
  mockVisibleSpaces = [...spaces, sharedSpace];
  const onConfirm = jest.fn();
  render(<KnowledgeSpaceDialog value={[]} onConfirm={onConfirm} onClose={jest.fn()} />);
  expect(screen.getByRole('heading', { name: 'Mine' })).toBeInTheDocument();
  expect(screen.getAllByRole('checkbox', { name: 'Product' })).toHaveLength(1);
  expect(screen.queryByRole('checkbox', { name: 'Unlisted space' })).toBeNull();
  fireEvent.click(screen.getByRole('checkbox', { name: 'Shared draft' }));
  fireEvent.click(screen.getByRole('button', { name: 'dshChat.confirmKnowledge' }));
  expect(onConfirm).toHaveBeenCalledWith([{ id: '48', name: 'Shared draft', type: 'space' }]);
});

test('a later page remains reachable from an empty current page', () => {
  mockVisibleSpaces = [];
  mockHasMore = true;
  const props = { value: [], onConfirm: jest.fn(), onClose: jest.fn() };
  const view = render(<KnowledgeSpaceDialog {...props} />);
  expect(screen.queryByText('dshChat.noKnowledge')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'dshChat.loadMoreKnowledge' }));
  expect(mockLoadMore).toHaveBeenCalledTimes(1);
  mockVisibleSpaces = [sharedSpace];
  mockHasMore = false;
  view.rerender(<KnowledgeSpaceDialog {...props} />);
  expect(screen.getByRole('checkbox', { name: 'Shared draft' })).toBeInTheDocument();
});

test('the picker can remove a selected space absent from the visible catalog', () => {
  const onConfirm = jest.fn();
  render(<KnowledgeSpaceDialog value={[{ id: '64', name: 'Configured space', type: 'space' }]}
    onConfirm={onConfirm} onClose={jest.fn()} />);
  const selected = screen.getByRole('checkbox', { name: 'Configured space' });
  expect(selected).toBeChecked();
  fireEvent.click(selected);
  expect(screen.queryByRole('checkbox', { name: 'Configured space' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'dshChat.confirmKnowledge' }));
  expect(onConfirm).toHaveBeenCalledWith([]);
});

test('expanding spaces and nested folders loads children on demand without changing selection (AC-01)', async () => {
  jest.mocked(getSpaceChildrenApi).mockImplementation(async ({ space_id, parent_id }) => {
    if (space_id === '1' && !parent_id) {
      return {
        data: [{ id: '10', name: 'Finance', type: FileType.FOLDER, tags: [], path: '', spaceId: '1', createdAt: '', updatedAt: '' }],
        page_size: 100, has_more: false, next_cursor: null,
      };
    }
    if (space_id === '1' && parent_id === '10') {
      return {
        data: [{ id: '11', name: 'Rules', type: FileType.FOLDER, tags: [], path: '', spaceId: '1', createdAt: '', updatedAt: '' }],
        page_size: 100, has_more: false, next_cursor: null,
      };
    }
    return { data: [], page_size: 100, has_more: false, next_cursor: null };
  });
  const onConfirm = jest.fn();
  render(<KnowledgeSpaceDialog value={[]} onConfirm={onConfirm} onClose={jest.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: 'dshChat.toggleSpaceExpand:Policy' }));
  const financeBox = await screen.findByRole('checkbox', { name: 'Finance' });
  expect(financeBox).not.toBeChecked();
  expect(screen.getByRole('checkbox', { name: 'Policy' })).not.toBeChecked();

  fireEvent.click(screen.getByRole('button', { name: 'dshChat.toggleFolderExpand:Finance' }));
  const rulesBox = await screen.findByRole('checkbox', { name: 'Rules' });
  expect(rulesBox).not.toBeChecked();
  expect(screen.getByText('dshChat.selectedKnowledge:0')).toBeInTheDocument();
  expect(onConfirm).not.toHaveBeenCalled();
});

test('searching by partial file or folder name distinguishes same-named items by path and selects directly (AC-02)', async () => {
  jest.mocked(searchSpaceChildrenApi).mockImplementation(async ({ space_id }) => {
    if (space_id === '1') {
      return {
        data: [
          {
            id: '21', name: 'Rules', type: FileType.FOLDER, tags: [], path: '', spaceId: '1',
            parentPath: [{ id: '10', name: 'Finance' }], createdAt: '', updatedAt: '',
          },
          {
            id: '22', name: 'Rules', type: FileType.FOLDER, tags: [], path: '', spaceId: '1',
            parentPath: [{ id: '12', name: 'Admin' }], createdAt: '', updatedAt: '',
          },
        ],
        has_more: false,
      };
    }
    return { data: [], has_more: false };
  });
  const onConfirm = jest.fn();
  render(<KnowledgeSpaceDialog value={[{ ...spaces[1], type: 'space' }]} defaultSpaceIds={['2']}
    onConfirm={onConfirm} onClose={jest.fn()} />);
  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Rul' } });
  const financeRules = await screen.findByRole('checkbox', { name: 'Policy / Finance / Rules' });
  const adminRules = await screen.findByRole('checkbox', { name: 'Policy / Admin / Rules' });
  expect(screen.getByText('Policy / Finance')).toBeInTheDocument();
  expect(screen.getByText('Policy / Admin')).toBeInTheDocument();
  fireEvent.click(financeRules);
  expect(adminRules).not.toBeChecked();
  fireEvent.click(screen.getByRole('button', { name: 'dshChat.confirmKnowledge' }));
  expect(onConfirm).toHaveBeenCalledWith([{
    id: '1',
    name: 'Policy',
    type: 'space',
    scopes: [{ type: 'folder', parentIds: ['10'], nodeId: '21', name: 'Rules', path: 'Policy / Finance / Rules' }],
  }]);
});

test('unchecking an inherited file keeps siblings on other pages and other spaces (AC-03)', async () => {
  jest.mocked(getSpaceChildrenApi).mockImplementation(async ({ space_id, parent_id, cursor }) => {
    if (space_id === '1' && !parent_id) {
      return {
        data: [{ id: '10', name: 'FolderA', type: FileType.FOLDER, tags: [], path: '', spaceId: '1', createdAt: '', updatedAt: '' }],
        page_size: 100, has_more: false, next_cursor: null,
      };
    }
    if (space_id === '1' && parent_id === '10' && cursor) {
      return {
        data: [{ id: '12', name: 'Keep.pdf', type: FileType.PDF, tags: [], path: '', spaceId: '1', createdAt: '', updatedAt: '' }],
        page_size: 100, has_more: false, next_cursor: null,
      };
    }
    if (space_id === '1' && parent_id === '10') {
      return {
        data: [{ id: '11', name: 'DocA.pdf', type: FileType.PDF, tags: [], path: '', spaceId: '1', createdAt: '', updatedAt: '' }],
        page_size: 100, has_more: true, next_cursor: "more",
      };
    }
    if (space_id === '2' && !parent_id) {
      return {
        data: [{ id: '20', name: 'DocB.pdf', type: FileType.PDF, tags: [], path: '', spaceId: '2', createdAt: '', updatedAt: '' }],
        page_size: 100, has_more: false, next_cursor: null,
      };
    }
    return { data: [], page_size: 100, has_more: false, next_cursor: null };
  });
  const onConfirm = jest.fn();
  render(<KnowledgeSpaceDialog value={[{ id: '1', name: 'Policy', type: 'space' }]} onConfirm={onConfirm} onClose={jest.fn()} />);
  fireEvent.click(screen.getByRole('button', { name: 'dshChat.toggleSpaceExpand:Policy' }));
  expect(await screen.findByRole('checkbox', { name: 'FolderA' })).toBeChecked();
  fireEvent.click(screen.getByRole('button', { name: 'dshChat.toggleFolderExpand:FolderA' }));
  const doc = await screen.findByRole('checkbox', { name: 'DocA.pdf' });
  expect(doc).toBeChecked();
  fireEvent.click(doc);
  await waitFor(() => expect(doc).not.toBeChecked());
  fireEvent.click(screen.getByRole('button', { name: 'dshChat.toggleSpaceExpand:Product' }));
  fireEvent.click(await screen.findByRole('checkbox', { name: 'DocB.pdf' }));
  fireEvent.click(screen.getByRole('button', { name: 'dshChat.confirmKnowledge' }));
  expect(onConfirm).toHaveBeenCalledWith([
    { id: '1', name: 'Policy', type: 'space', scopes: [{ type: 'file', parentIds: ['10'], nodeId: '12', name: 'Keep.pdf', path: 'Policy / FolderA / Keep.pdf' }] },
    { id: '2', name: 'Product', type: 'space', scopes: [{ type: 'file', parentIds: [], nodeId: '20', name: 'DocB.pdf', path: 'Product / DocB.pdf' }] },
  ]);
});

test('canceling edits restores the applied folder scope on reopen (AC-04)', async () => {
  jest.mocked(getSpaceChildrenApi).mockResolvedValue({
    data: [
      { id: '10', name: 'FolderA', type: FileType.FOLDER, tags: [], path: '', spaceId: '1', createdAt: '', updatedAt: '' },
      { id: '11', name: 'FolderB', type: FileType.FOLDER, tags: [], path: '', spaceId: '1', createdAt: '', updatedAt: '' },
    ],
    page_size: 100, has_more: false, next_cursor: null,
  });
  const applied = [{
    id: '1',
    name: 'Policy',
    type: 'space' as const,
    scopes: [{ type: 'folder' as const, nodeId: '10', name: 'FolderA', path: 'Policy / FolderA' }],
  }];
  const onConfirm = jest.fn();
  const first = render(<KnowledgeSpaceDialog value={applied} onConfirm={onConfirm} onClose={jest.fn()} />);
  expect(screen.getByText('Policy / FolderA')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'dshChat.toggleSpaceExpand:Policy' }));
  fireEvent.click(await screen.findByRole('checkbox', { name: 'FolderA' }));
  fireEvent.click(screen.getByRole('checkbox', { name: 'FolderB' }));
  fireEvent.click(screen.getByText('com_ui_cancel'));
  expect(onConfirm).not.toHaveBeenCalled();
  first.unmount();

  render(<KnowledgeSpaceDialog value={applied} onConfirm={onConfirm} onClose={jest.fn()} />);
  expect(screen.getByText('Policy / FolderA')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'dshChat.toggleSpaceExpand:Policy' }));
  expect(await screen.findByRole('checkbox', { name: 'FolderA' })).toBeChecked();
  expect(screen.getByRole('checkbox', { name: 'FolderB' })).not.toBeChecked();
});
