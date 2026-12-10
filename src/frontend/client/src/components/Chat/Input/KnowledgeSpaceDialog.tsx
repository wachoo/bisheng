import { useLayoutEffect, useState } from 'react';
import { BookOpen } from 'lucide-react';
import { Button, Checkbox, Modal, SearchInput } from '@bisheng/ui';
import { useCategorizedKnowledgeSpaces, useLocalize } from '~/hooks';
import useDebounce from '~/hooks/Input/useDebounce';
import { useKnowledgeSpaceAccess } from '~/hooks/useKnowledgeSpaceAccess';
import { useVisibleKnowledgeSpaces } from '~/hooks/useVisibleKnowledgeSpaces';
import { selectVisibleKnowledgeSpace } from '~/hooks/visibleKnowledgeAccess';
import { MAX_CONVERSATION_KNOWLEDGE_SPACES } from './composerKnowledge';
import type { KnowledgeItem } from './knowledgeTypes';

interface KnowledgeSpaceDialogProps {
  value: KnowledgeItem[];
  onConfirm: (value: KnowledgeItem[]) => void;
  onClose: () => void;
}

export function KnowledgeSpaceDialog({ value, onConfirm, onClose }: KnowledgeSpaceDialogProps) {
  const localize = useLocalize();
  const [keyword, setKeyword] = useState('');
  const [draft, setDraft] = useState(() => value.filter(item => item.type === 'space'));
  const debouncedKeyword = useDebounce(keyword.trim(), 300);
  const { groups: categories } = useCategorizedKnowledgeSpaces();
  const catalog = useVisibleKnowledgeSpaces({ keyword: debouncedKeyword });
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

  const selectedIds = new Set(draft.map(item => item.id));
  const unselected = catalog.spaces.filter(space => !selectedIds.has(space.id));
  const allChecked = visibleIds.size > 0 && unselected.length === 0;
  const someChecked = unselected.length < visibleIds.size;
  const remaining = MAX_CONVERSATION_KNOWLEDGE_SPACES - available.length;
  const atLimit = remaining <= 0;

  const handleToggleAll = () => {
    if (allChecked || (someChecked && atLimit)) {
      setDraft(current => current.filter(item => !visibleIds.has(item.id)));
      return;
    }
    const additions = unselected.slice(0, remaining).map(selectVisibleKnowledgeSpace);
    setDraft(current => [...current, ...additions]);
  };

  const handleToggle = (space: { id: string; name: string }) => {
    setDraft(current => current.some(item => item.id === space.id)
      ? current.filter(item => item.id !== space.id)
      : [...current, selectVisibleKnowledgeSpace(space)]);
  };

  const handleConfirm = () => {
    onConfirm([...value.filter(item => item.type !== 'space'), ...available]);
    onClose();
  };

  return <Modal open onOpenChange={open => { if (!open) onClose(); }}
    title={localize('dshChat.selectKnowledge')} closeLabel={localize('com_ui_close')}
    className="dsh-knowledge-dialog" overlayClassName="dsh-knowledge-overlay" bodyClassName="flex flex-col"
    footer={<>
      <span className="mr-auto self-center text-body-sm text-text-3" aria-live="polite">
        {localize('dshChat.selectedKnowledge', { count: available.length })}
      </span>
      <Button color="default" variant="outlined" className="dsh-knowledge-cancel" onClick={onClose}>{localize('com_ui_cancel')}</Button>
      <Button onClick={handleConfirm} disabled={catalog.isError || isFetching || checking || failed || remaining < 0}>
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
          disabled={isFetching || catalog.isError || !visibleIds.size || (!someChecked && atLimit)}
          onCheckedChange={handleToggleAll} />
        {localize('workstation.messageExport.selectAll')}
      </label>
      <span>{localize('dshChat.modifiedColumn')}</span>
    </div>
    <div className="dsh-knowledge-list mt-4 min-h-[200px] overflow-y-auto" aria-busy={isFetching}>
      {displayGroups.map(group => <section key={group.key} className="mb-4">
        <h3 className="mb-2 text-body-sm text-text-3">{group.label}</h3>
        {group.spaces.map(space => {
          const checked = selectedIds.has(space.id);
          const updatedAt = 'updatedAt' in space ? space.updatedAt : undefined;
          return <label key={space.id} className="dsh-knowledge-row flex cursor-pointer items-center gap-3 rounded-lg px-2 py-3 hover:bg-fill-2" data-selected={checked}>
            <Checkbox checked={checked} disabled={!checked && (atLimit || isFetching || catalog.isError)}
              onCheckedChange={() => handleToggle(space)} aria-label={space.name} />
            <span className="dsh-knowledge-icon"><BookOpen size={18} aria-hidden /></span>
            <span className="min-w-0 flex-1 truncate text-body text-text-1" title={space.name}>{space.name}</span>
            <time className="dsh-knowledge-modified" dateTime={updatedAt || undefined}>
              {updatedAt && !Number.isNaN(Date.parse(updatedAt)) ? new Date(updatedAt).toLocaleDateString() : '—'}
            </time>
          </label>;
        })}
      </section>)}
      {catalog.isError ? <div role="alert" className="flex flex-col items-center gap-3 py-10 text-text-3">
        <span>{localize('dshChat.knowledgeLoadError')}</span>
        <Button color="default" variant="outlined" onClick={() => { void catalog.retry(); }}>{localize('dshChat.retryKnowledge')}</Button>
      </div> : isFetching ? (
        <p role="status" className="py-3 text-center text-text-3">{localize('dshChat.loadingKnowledge')}</p>
      ) : displayGroups.length === 0 && !catalog.hasMore ? (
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
