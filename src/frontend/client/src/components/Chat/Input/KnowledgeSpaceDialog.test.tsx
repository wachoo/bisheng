import { fireEvent, render, screen, waitFor } from '@testing-library/react';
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
  useLocalize: () => (key: string, args?: { count: number }) => args ? `${key}:${args.count}` : key,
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
