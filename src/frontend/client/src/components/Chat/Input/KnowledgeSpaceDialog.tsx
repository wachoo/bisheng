import { useLayoutEffect, useRef, useState } from 'react';
import { BookOpen, ChevronDown, ChevronRight, FileText, Folder } from 'lucide-react';
import { Button, Checkbox, Modal, SearchInput } from '@bisheng/ui';
import { scopeChecked, useScopeTree } from '@bisheng/knowledge/scope-tree';
import { FileType, getSpaceChildrenApi } from '~/api/knowledge';
import { useCategorizedKnowledgeSpaces, useLocalize } from '~/hooks';
import useDebounce from '~/hooks/Input/useDebounce';
import { useKnowledgeSpaceAccess } from '~/hooks/useKnowledgeSpaceAccess';
import { useVisibleKnowledgeSpaces } from '~/hooks/useVisibleKnowledgeSpaces';
import { selectVisibleKnowledgeSpace } from '~/hooks/visibleKnowledgeAccess';
import {
  hasExplicitNodeScopes,
  isWholeSpaceSelected,
  MAX_CONVERSATION_KNOWLEDGE_SPACES,
} from './composerKnowledge';
import { branchKey, useKnowledgeTree } from './useKnowledgeTree';
import type { KnowledgeItem, KnowledgeScopeNode } from './knowledgeTypes';

interface KnowledgeSpaceDialogProps {
  value: KnowledgeItem[];
  defaultSpaceIds?: string[];
  onConfirm: (value: KnowledgeItem[]) => void;
  onClose: () => void;
}

export function KnowledgeSpaceDialog({ value, defaultSpaceIds = [], onConfirm, onClose }: KnowledgeSpaceDialogProps) {
  const localize = useLocalize();
  const [keyword, setKeyword] = useState('');
  const [draft, setDraft] = useState<KnowledgeItem[]>(() => value.filter(item => item.type === 'space'));
  const untouchedDefaults = useRef(new Set(defaultSpaceIds));

  const debouncedKeyword = useDebounce(keyword.trim(), 300);
  const { groups: categories } = useCategorizedKnowledgeSpaces();
  const catalog = useVisibleKnowledgeSpaces({ keyword: debouncedKeyword });
  const {
    expanded, branches, searchHits, searchingNodes, searchNodesError,
    setSearchAttempt, loadChildren, handleToggleExpand,
  } = useKnowledgeTree(debouncedKeyword, catalog);
  const isFetching = catalog.isFetching || keyword.trim() !== debouncedKeyword;
  const { available, message, checking, failed } = useKnowledgeSpaceAccess(draft, 'knowledge-picker');

  useLayoutEffect(() => {
    const presentation = window.dshChatPresentation;
    presentation?.reportKnowledgeDialog?.(true);
    return () => presentation?.reportKnowledgeDialog?.(false);
  }, []);

  // Use category membership only to group the current permission-scoped catalog.
  const uncategorized = new Map(catalog.spaces.map(space => [space.id, space]));
  const visibleIds = new Set(uncategorized.keys());
  const groups = categories.map(category => ({
    key: category.key,
    label: category.label,
    spaces: category.spaces.flatMap(({ id }) => {
      const space = uncategorized.get(id);
      uncategorized.delete(id);
      return space ? [space] : [];
    }),
  }));
  const unlisted = draft.filter(item => !visibleIds.has(item.id) &&
    item.name.toLowerCase().includes(debouncedKeyword.toLowerCase()));
  const displayGroups = [
    { key: 'selected', label: localize('com_knowledge.selected_spaces'), spaces: unlisted },
    ...groups,
    { key: 'other', label: localize('com_knowledge.other_spaces'), spaces: [...uncategorized.values()] },
  ].filter(group => group.spaces.length > 0);

  const draftBySpaceId = new Map(draft.map(item => [item.id, item]));
  const selectedIds = new Set(draft.map(item => item.id));
  const loadedChildren = (id: string) => (parentId?: string): KnowledgeScopeNode[] | undefined => {
    const branch = branches[branchKey(id, parentId)];
    if (!branch || branch.loading || branch.error || branch.hasMore) return;
    return branch.items.map(item => ({ type: item.type === FileType.FOLDER ? 'folder' : 'file', nodeId: item.id }));
  };
  function checkedState(id: string, node: KnowledgeScopeNode) {
    return scopeChecked(selection(id), node, loadedChildren(id));
  }
  const unselected = catalog.spaces.filter(space => checkedState(space.id, { type: 'space' }) !== true);
  const allChecked = visibleIds.size > 0 && unselected.length === 0;
  const someChecked = catalog.spaces.some(space => selectedIds.has(space.id));
  const remaining = MAX_CONVERSATION_KNOWLEDGE_SPACES - available.length;
  const atLimit = remaining <= 0;

  const handleToggleAll = () => {
    tree.cancel();
    for (const id of visibleIds) untouchedDefaults.current.delete(id);
    if (allChecked || (someChecked && atLimit)) {
      setDraft(current => current.filter(item => !visibleIds.has(item.id)));
      return;
    }
    const existingIds = new Set(draft.map(item => item.id));
    let slots = remaining;
    const nextDraft = [...draft];
    for (const space of unselected) {
      if (existingIds.has(space.id)) {
        const idx = nextDraft.findIndex(item => item.id === space.id);
        if (idx >= 0) {
          const updated = { ...nextDraft[idx] };
          delete updated.scopes;
          nextDraft[idx] = updated;
        }
        continue;
      }
      if (slots <= 0) break;
      nextDraft.push(selectVisibleKnowledgeSpace(space));
      slots -= 1;
    }
    setDraft(nextDraft);
  };

  const tree = useScopeTree(async (spaceId, parentId, cursor) => {
    const page = await getSpaceChildrenApi({ space_id: spaceId, parent_id: parentId, cursor, page_size: 100 });
    return {
      items: page.data.map(item => ({ id: item.id, name: item.name, folder: item.type === FileType.FOLDER })),
      more: page.has_more,
      cursor: page.next_cursor,
    };
  });

  function selection(id: string): KnowledgeScopeNode[] {
    const entry = draftBySpaceId.get(id);
    return isWholeSpaceSelected(entry) ? [{ type: 'space' }] : entry?.scopes ?? [];
  }

  const handleToggleScope = (space: { id: string; name: string }, node: KnowledgeScopeNode) => {
    void tree.toggle(space, selection(space.id), node, loadedChildren(space.id), scopes => {
      untouchedDefaults.current.delete(space.id);
      const next = draft.filter(item => item.id !== space.id);
      if (scopes.length) {
        const entry: KnowledgeItem = { ...(draftBySpaceId.get(space.id) ?? selectVisibleKnowledgeSpace(space)) };
        if (scopes[0].type === 'space') delete entry.scopes;
        else entry.scopes = scopes;
        const index = draft.findIndex(item => item.id === space.id);
        next.splice(index < 0 ? next.length : index, 0, entry);
      }
      setDraft(node.type === 'space' ? next : next.filter(item =>
        !untouchedDefaults.current.has(item.id) || item.tag || item.scopes?.length,
      ));
    });
  };

  const handleConfirm = () => {
    onConfirm([...value.filter(item => item.type !== 'space'), ...available]);
    onClose();
  };

  const renderBranch = (space: { id: string; name: string }, parentId: string | undefined, parentSegments: string[], parentIds: string[]) => {
    const depth = parentIds.length + 1;
    const key = branchKey(space.id, parentId);
    const branch = branches[key];
    const indentPx = depth * 20;
    if (!branch || branch.loading) {
      return <p role="status" className="py-2 text-body-sm text-text-3" style={{ paddingLeft: indentPx + 28 }}>
        {localize('dshChat.loadingKnowledge')}
      </p>;
    }
    if (branch.error) {
      return <div role="alert" className="flex items-center gap-2 py-2 text-body-sm text-text-3" style={{ paddingLeft: indentPx + 28 }}>
        <span>{localize('dshChat.knowledgeLoadError')}</span>
        <Button color="default" variant="outlined" size="sm" onClick={() => { void loadChildren(space.id, parentId); }}>
          {localize('dshChat.retryKnowledge')}
        </Button>
      </div>;
    }
    if (branch.items.length === 0) {
      return <p className="py-2 text-body-sm text-text-3" style={{ paddingLeft: indentPx + 28 }}>
        {localize('dshChat.emptyKnowledgeFolder')}
      </p>;
    }
    const spaceAlreadySelected = selectedIds.has(space.id);
    return <div role="group">
      {branch.items.map(child => {
        const isFolder = child.type === FileType.FOLDER;
        const nodeType: 'folder' | 'file' = isFolder ? 'folder' : 'file';
        const childKey = branchKey(space.id, child.id);
        const childExpanded = !!expanded[childKey];
        const childSegments = [...parentSegments, child.name];
        const fullPath = childSegments.join(' / ');
        const node = { type: nodeType, nodeId: child.id, name: child.name, path: fullPath, parentIds };
        const childChecked = checkedState(space.id, node);
        const disabled = !childChecked && !spaceAlreadySelected && (atLimit || isFetching || catalog.isError);
        return <div key={`${nodeType}:${child.id}`}>
          <div className="dsh-knowledge-row flex items-center gap-2 rounded-lg px-2 py-2 hover:bg-fill-2"
            style={{ paddingLeft: indentPx + 8 }} data-selected={childChecked}>
            {isFolder ? (
              <button type="button" className="flex h-5 w-5 shrink-0 items-center justify-center rounded text-text-3 hover:bg-fill-3"
                aria-label={localize('dshChat.toggleFolderExpand', { name: child.name })}
                aria-expanded={childExpanded}
                onClick={() => handleToggleExpand(space.id, child.id)}>
                {childExpanded ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />}
              </button>
            ) : <span className="h-5 w-5 shrink-0" aria-hidden />}
            <Checkbox checked={childChecked} disabled={tree.pending || disabled}
              onCheckedChange={() => handleToggleScope(space, node)}
              aria-label={child.name} />
            <span className="dsh-knowledge-icon shrink-0 text-text-3">
              {isFolder ? <Folder size={16} aria-hidden /> : <FileText size={16} aria-hidden />}
            </span>
            <span className="min-w-0 flex-1 truncate text-body text-text-1" title={fullPath}>{child.name}</span>
            <time className="dsh-knowledge-modified" dateTime={child.updatedAt || undefined}>
              {child.updatedAt && !Number.isNaN(Date.parse(child.updatedAt)) ? new Date(child.updatedAt).toLocaleDateString() : '—'}
            </time>
          </div>
          {isFolder && childExpanded && renderBranch(space, child.id, childSegments, [...parentIds, child.id])}
        </div>;
      })}
      {branch.hasMore && <div className="py-1" style={{ paddingLeft: indentPx + 28 }}>
        <Button color="default" variant="outlined" size="sm" onClick={() => { void loadChildren(space.id, parentId, branch.nextCursor); }}>
          {localize('dshChat.loadMoreKnowledge')}
        </Button>
      </div>}
    </div>;
  };

  const hasContent = displayGroups.length > 0 || searchHits.length > 0;

  return <Modal open onOpenChange={open => { if (!open) onClose(); }}
    title={localize('dshChat.selectKnowledge')} closeLabel={localize('com_ui_close')}
    className="dsh-knowledge-dialog" overlayClassName="dsh-knowledge-overlay" bodyClassName="flex flex-col"
    footer={<>
      <span className="mr-auto self-center text-body-sm text-text-3" aria-live="polite">
        {tree.failed ? localize('dshChat.knowledgeLoadError') : tree.pending
          ? localize('dshChat.loadingKnowledge') : localize('dshChat.selectedKnowledge', { count: available.length })}
      </span>
      <Button color="default" variant="outlined" className="dsh-knowledge-cancel" onClick={onClose}>{localize('com_ui_cancel')}</Button>
      <Button onClick={handleConfirm} disabled={tree.pending || tree.failed || catalog.isError || isFetching || checking || failed || remaining < 0}>
        {localize('dshChat.confirmKnowledge')}
      </Button>
    </>}
  >
    <SearchInput value={keyword} onChange={event => setKeyword(event.target.value)}
      placeholder={localize('dshChat.searchKnowledge')} aria-label={localize('dshChat.searchKnowledge')} />
    <div className="dsh-knowledge-columns">
      <label className="flex cursor-pointer items-center gap-3">
        <Checkbox aria-label={localize('workstation.messageExport.selectAll')}
          checked={allChecked || (someChecked ? 'indeterminate' : false)}
          disabled={tree.pending || isFetching || catalog.isError || !visibleIds.size || (!someChecked && atLimit)}
          onCheckedChange={handleToggleAll} />
        {localize('workstation.messageExport.selectAll')}
      </label>
      <span>{localize('dshChat.modifiedColumn')}</span>
    </div>
    <div className="dsh-knowledge-list mt-4 min-h-[200px] overflow-y-auto" aria-busy={isFetching || searchingNodes}>
      {displayGroups.map(group => <section key={group.key} className="mb-4">
        <h3 className="mb-2 text-body-sm text-text-3">{group.label}</h3>
        {group.spaces.map(space => {
          const entry = draftBySpaceId.get(space.id);
          const wholeSelected = checkedState(space.id, { type: 'space' }) === true;
          const partialSelected = !wholeSelected && hasExplicitNodeScopes(entry);
          const spaceKey = branchKey(space.id);
          const isSpaceExpanded = !!expanded[spaceKey];
          const updatedAt = 'updatedAt' in space ? space.updatedAt : undefined;
          const explicitScopes = entry?.scopes?.filter(scope => scope.type !== 'space') ?? [];
          return <div key={space.id}>
            <div className="dsh-knowledge-row flex items-center gap-2 rounded-lg px-2 py-3 hover:bg-fill-2" data-selected={wholeSelected || partialSelected}>
              <button type="button" className="flex h-5 w-5 shrink-0 items-center justify-center rounded text-text-3 hover:bg-fill-3"
                aria-label={localize('dshChat.toggleSpaceExpand', { name: space.name })}
                aria-expanded={isSpaceExpanded}
                onClick={() => handleToggleExpand(space.id)}>
                {isSpaceExpanded ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />}
              </button>
              <Checkbox checked={wholeSelected ? true : (partialSelected ? 'indeterminate' : false)}
                disabled={tree.pending || (!wholeSelected && !partialSelected && (atLimit || isFetching || catalog.isError))}
                onCheckedChange={() => handleToggleScope(space, { type: 'space' })} aria-label={space.name} />
              <span className="dsh-knowledge-icon"><BookOpen size={18} aria-hidden /></span>
              <span className="min-w-0 flex-1 truncate text-body text-text-1" title={space.name}>{space.name}</span>
              <time className="dsh-knowledge-modified" dateTime={updatedAt || undefined}>
                {updatedAt && !Number.isNaN(Date.parse(updatedAt)) ? new Date(updatedAt).toLocaleDateString() : '—'}
              </time>
            </div>
            {!isSpaceExpanded && explicitScopes.length > 0 && <div className="mb-1 flex flex-wrap gap-1 pl-9 pr-2">
              {explicitScopes.map(scope => <span key={`${scope.type}:${scope.nodeId}`}
                className="inline-flex max-w-full items-center gap-1 rounded bg-fill-2 px-2 py-0.5 text-caption text-text-2">
                <span className="truncate">{scope.path || scope.name || scope.nodeId}</span>
                <button type="button" className="text-text-3 hover:text-text-1"
                  aria-label={localize('dshChat.removeKnowledgeScope', { name: scope.name || scope.nodeId || '' })}
                  onClick={() => handleToggleScope(space, scope)}>×</button>
              </span>)}
            </div>}
            {isSpaceExpanded && renderBranch(space, undefined, [space.name], [])}
          </div>;
        })}
      </section>)}

      {debouncedKeyword && (searchHits.length > 0 || searchingNodes || searchNodesError) && <section className="mb-4">
        <h3 className="mb-2 text-body-sm text-text-3">{localize('dshChat.matchedFilesAndFolders')}</h3>
        {searchingNodes && <p role="status" className="py-2 text-center text-body-sm text-text-3">{localize('dshChat.loadingKnowledge')}</p>}
        {searchNodesError && !searchingNodes && <div role="alert" className="flex items-center justify-center gap-2 py-3 text-body-sm text-text-3">
          <span>{localize('dshChat.knowledgeLoadError')}</span>
          <Button color="default" variant="outlined" size="sm" onClick={() => setSearchAttempt(n => n + 1)}>{localize('dshChat.retryKnowledge')}</Button>
        </div>}
        {searchHits.map(hit => {
          const node = {
            type: hit.nodeType, nodeId: hit.nodeId, name: hit.name, path: hit.fullPath, parentIds: hit.parentIds,
          };
          const checked = checkedState(hit.spaceId, node);
          const disabled = !checked && !selectedIds.has(hit.spaceId) && (atLimit || isFetching || catalog.isError);
          return <label key={`${hit.spaceId}:${hit.nodeType}:${hit.nodeId}`}
            className="dsh-knowledge-row flex cursor-pointer items-center gap-3 rounded-lg px-2 py-2.5 hover:bg-fill-2"
            data-selected={checked}>
            <Checkbox checked={checked} disabled={tree.pending || disabled}
              onCheckedChange={() => handleToggleScope(
                { id: hit.spaceId, name: hit.spaceName },
                node,
              )}
              aria-label={hit.fullPath} />
            <span className="dsh-knowledge-icon shrink-0 text-text-3">
              {hit.nodeType === 'folder' ? <Folder size={16} aria-hidden /> : <FileText size={16} aria-hidden />}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-body text-text-1" title={hit.name}>{hit.name}</span>
              <span className="block truncate text-caption text-text-3" title={hit.parentPathLabel}>{hit.parentPathLabel}</span>
            </span>
            <time className="dsh-knowledge-modified" dateTime={hit.updatedAt || undefined}>
              {hit.updatedAt && !Number.isNaN(Date.parse(hit.updatedAt)) ? new Date(hit.updatedAt).toLocaleDateString() : '—'}
            </time>
          </label>;
        })}
      </section>}

      {catalog.isError ? <div role="alert" className="flex flex-col items-center gap-3 py-10 text-text-3">
        <span>{localize('dshChat.knowledgeLoadError')}</span>
        <Button color="default" variant="outlined" onClick={() => { void catalog.retry(); }}>{localize('dshChat.retryKnowledge')}</Button>
      </div> : isFetching ? (
        <p role="status" className="py-3 text-center text-text-3">{localize('dshChat.loadingKnowledge')}</p>
      ) : !hasContent && !searchingNodes && !searchNodesError && !catalog.hasMore ? (
        <p role="status" className="py-10 text-center text-text-3">{localize(debouncedKeyword ? 'dshChat.noKnowledgeMatch' : 'dshChat.noKnowledge')}</p>
      ) : null}
      {catalog.hasMore && !catalog.isError && <div className="flex justify-center">
        <Button color="default" variant="outlined" aria-disabled={isFetching || undefined}
          onClick={isFetching ? undefined : catalog.loadMore}>{localize('dshChat.loadMoreKnowledge')}</Button>
      </div>}
    </div>
    {message && <p role="status" className="text-body-sm text-danger">{message}</p>}
    {atLimit && <p role="status" className="text-body-sm text-text-3">{localize('dshChat.knowledgeLimit')}</p>}
  </Modal>;
}
