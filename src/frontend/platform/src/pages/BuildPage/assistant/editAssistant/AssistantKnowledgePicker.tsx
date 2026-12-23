import { Button, Checkbox, Input, Modal, Tabs } from '@bisheng/ui';
import { Outlined } from 'bisheng-icons';
import { ChevronDown, ChevronRight, FileText, Folder, Database, X } from 'lucide-react';
import { Link } from 'react-router-dom';
import type { KnowledgeSpaceScope } from '@/types/assistant';
import { scopeKey } from './knowledgeScope';
import { treeNodeKey, useAssistantKnowledgePicker, type AssistantKnowledgePickerProps } from './useAssistantKnowledgePicker';

export function AssistantKnowledgePicker(props: AssistantKnowledgePickerProps) {
    const {
        t, allowQa, open, tab,
        setTab, draftScopes, draftQaItems, expandedKeys,
        setExpandedKeys, childrenByKey, setChildrenByKey, spaceKeyword,
        setSpaceKeyword, searchHits, searching, effectiveScopes,
        savedQaItems, preservedNonManaged, errorKeySet, allSpaces,
        matchedSpaces, qaCandidates, loadNodeChildren, handleOpen,
        handleCancel, handleApply, handleRemoveScope, handleRemoveQa,
        handleRemovePreserved, handleToggleExpand, handleToggleDraftScope, handleToggleDraftQa,
        tree, checkedState, draftQaIdSet, getScopeDisplayLabel,
    } = useAssistantKnowledgePicker(props);

    const renderChildrenTree = (
        spaceId: number,
        parentId: number | null,
        parentPathText: string,
        depth: number,
    ) => {
        const key = treeNodeKey(spaceId, parentId);
        const state = childrenByKey[key];
        if (!state || (state.loading && !state.loaded)) {
            return (
                <div
                    className="py-1.5 text-xs text-muted-foreground"
                    style={{ paddingLeft: `${depth * 20 + 28}px` }}
                >
                    {t('loading')}
                </div>
            );
        }
        if (state.items.length === 0) {
            return (
                <div
                    className="py-1.5 text-xs text-muted-foreground"
                    style={{ paddingLeft: `${depth * 20 + 28}px` }}
                >
                    {t('build.emptyFolder')}
                </div>
            );
        }
        return (
            <div>
                {state.items.map((child) => {
                    const isFolder = child.file_type === 0;
                    const scope: KnowledgeSpaceScope = {
                        space_id: spaceId,
                        type: isFolder ? 'folder' : 'file',
                        node_id: child.id,
                    };
                    const checked = checkedState(scope);
                    const childKey = treeNodeKey(spaceId, child.id);
                    const isExpanded = expandedKeys.has(childKey);
                    const childPath = `${parentPathText} / ${child.file_name}`;

                    return (
                        <div key={`${spaceId}-${child.file_type}-${child.id}`}>
                            <div
                                className="flex items-center gap-1.5 rounded px-2 py-1.5 hover:bg-muted/60"
                                style={{ paddingLeft: `${depth * 20 + 8}px` }}
                            >
                                {isFolder ? (
                                    <button
                                        type="button"
                                        aria-label={`${isExpanded ? t('build.collapseFolder') : t('build.expandFolder')} ${child.file_name}`}
                                        className="flex h-5 w-5 shrink-0 items-center justify-center rounded hover:bg-muted"
                                        onClick={() =>
                                            handleToggleExpand(spaceId, child.id, childPath)
                                        }
                                    >
                                        {isExpanded ? (
                                            <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
                                        ) : (
                                            <ChevronRight className="h-3.5 w-3.5 text-muted-foreground" />
                                        )}
                                    </button>
                                ) : (
                                    <span className="h-5 w-5 shrink-0" />
                                )}
                                <Checkbox
                                    disabled={tree.pending}
                                    checked={checked}
                                    aria-label={child.file_name}
                                    onCheckedChange={() => handleToggleDraftScope(scope)}
                                />
                                {isFolder ? (
                                    <Folder className="h-4 w-4 shrink-0 text-amber-500" />
                                ) : (
                                    <FileText className="h-4 w-4 shrink-0 text-blue-500" />
                                )}
                                <span
                                    className="cursor-pointer truncate text-sm"
                                    onClick={() => handleToggleDraftScope(scope)}
                                >
                                    {child.file_name}
                                </span>
                            </div>
                            {isFolder &&
                                isExpanded &&
                                renderChildrenTree(spaceId, child.id, childPath, depth + 1)}
                        </div>
                    );
                })}
                {state.hasMore && (
                    <div style={{ paddingLeft: `${depth * 20 + 28}px` }} className="py-1">
                        <Button
                            variant="link"
                            size="sm"
                            disabled={state.loading}
                            onClick={() =>
                                void loadNodeChildren(
                                    spaceId,
                                    parentId,
                                    parentPathText,
                                    state.nextCursor,
                                )
                            }
                        >
                            {t('build.loadMore')}
                        </Button>
                    </div>
                )}
            </div>
        );
    };

    const totalSelectedCount =
        preservedNonManaged.length + effectiveScopes.length + savedQaItems.length;
    const draftTotalCount = draftScopes.length + draftQaItems.length;
    const trimmedKeyword = spaceKeyword.trim();

    return (
        <div className="w-full">
            <div
                role="combobox"
                aria-expanded={open}
                aria-label={t('build.selectKnowledgeBase')}
                tabIndex={0}
                onClick={handleOpen}
                onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        handleOpen();
                    }
                }}
                className="flex min-h-9 w-full cursor-pointer flex-wrap items-center gap-1.5 rounded-md border border-input bg-background px-3 py-1.5 text-sm hover:border-primary/60"
            >
                {totalSelectedCount === 0 && (
                    <span className="text-muted-foreground">
                        {t('build.selectKnowledgeBase')}
                    </span>
                )}
                {preservedNonManaged.map((item) => {
                    const isInvalid = errorKeySet.has(String(item.id));
                    return (
                        <span
                            key={`preserved-${item.id}`}
                            className={`inline-flex max-w-full items-center gap-1 rounded bg-muted px-2 py-0.5 text-xs ${isInvalid ? 'text-danger' : ''}`}
                        >
                            <span className="truncate">
                                {item.name || `${t('references.saved')}: ${item.id}`}
                            </span>
                            <button
                                type="button"
                                aria-label={t('delete')}
                                className="shrink-0 hover:opacity-75"
                                onClick={(e) => {
                                    e.stopPropagation();
                                    handleRemovePreserved(item.id);
                                }}
                            >
                                <X className="h-3 w-3" />
                            </button>
                        </span>
                    );
                })}
                {effectiveScopes.map((scope) => {
                    const isInvalid = errorKeySet.has(String(scope.space_id));
                    const label = getScopeDisplayLabel(scope);
                    return (
                        <span
                            key={scopeKey(scope)}
                            className={`inline-flex max-w-full items-center gap-1 rounded bg-muted px-2 py-0.5 text-xs ${isInvalid ? 'text-danger' : ''}`}
                        >
                            <span className="truncate" title={label}>
                                {label}
                            </span>
                            <button
                                type="button"
                                aria-label={t('delete')}
                                className="shrink-0 hover:opacity-75"
                                onClick={(e) => {
                                    e.stopPropagation();
                                    handleRemoveScope(scope);
                                }}
                            >
                                <X className="h-3 w-3" />
                            </button>
                        </span>
                    );
                })}
                {savedQaItems.map((item) => (
                    <span
                        key={`qa-${item.id}`}
                        className="inline-flex max-w-full items-center gap-1 rounded bg-muted px-2 py-0.5 text-xs"
                    >
                        <span className="truncate">
                            {item.name || `${t('references.saved')}: ${item.id}`}
                        </span>
                        <button
                            type="button"
                            aria-label={t('delete')}
                            className="shrink-0 hover:opacity-75"
                            onClick={(e) => {
                                e.stopPropagation();
                                handleRemoveQa(item.id);
                            }}
                        >
                            <X className="h-3 w-3" />
                        </button>
                    </span>
                ))}
            </div>

            <Modal
                open={open}
                onOpenChange={(nextOpen) => {
                    if (!nextOpen) handleCancel();
                }}
                size="medium"
                title={t('build.selectKnowledgeScope')}
                footer={
                    <div className="flex w-full items-center justify-between gap-2">
                        <span className="text-xs text-muted-foreground">
                            {tree.failed ? t('bench.fetchKbFailed') : tree.pending
                                ? t('loading') : t('build.selectedScopeCount', { count: draftTotalCount })}
                        </span>
                        <div className="flex items-center gap-2">
                            <Button variant="outlined" color="default" onClick={handleCancel}>
                                {t('cancel')}
                            </Button>
                            <Button variant="solid" disabled={tree.pending || tree.failed} onClick={handleApply}>
                                {t('build.applySelection')}
                            </Button>
                        </div>
                    </div>
                }
            >
                <div className="flex flex-col gap-3 py-2">
                    {allowQa && (
                        <Tabs
                            activeKey={tab}
                            onChange={(key) => setTab(key as 'space' | 'qa')}
                            items={[
                                { key: 'space', label: t('build.knowledgeSpace') },
                                { key: 'qa', label: t('lib.qaData') },
                            ]}
                        />
                    )}

                    {tab === 'space' ? (
                        <>
                            <Input
                                value={spaceKeyword}
                                allowClear
                                placeholder={t('build.searchKnowledgeScopePlaceholder')}
                                onChange={(e) => setSpaceKeyword(e.target.value)}
                            />
                            <div className="flex items-center justify-between text-xs">
                                <Link to="/filelib" target="_blank">
                                    <Button variant="link" size="sm">
                                        <Outlined.Plus size={14} className="mr-1" />
                                        {t('build.createNewKnowledge')}
                                    </Button>
                                </Link>
                                <Button
                                    variant="link"
                                    size="sm"
                                    onClick={() => {
                                        setChildrenByKey({});
                                        setExpandedKeys(new Set());
                                        allSpaces.refresh();
                                        if (trimmedKeyword) matchedSpaces.refresh();
                                    }}
                                >
                                    <Outlined.Refresh size={14} className="mr-1" />
                                    {t('build.refresh')}
                                </Button>
                            </div>

                            <div className="max-h-[360px] overflow-y-auto rounded-md border border-border p-1.5">
                                {trimmedKeyword ? (
                                    <div>
                                        {matchedSpaces.items.map((space) => {
                                            const spaceId = Number(space.id);
                                            const spaceName = String(space.name ?? '');
                                            const scope: KnowledgeSpaceScope = {
                                                space_id: spaceId,
                                                type: 'space',
                                            };
                                            const checked = checkedState(scope);
                                            return (
                                                <div
                                                    key={`search-space-${spaceId}`}
                                                    className="flex items-center gap-2 rounded px-2 py-1.5 hover:bg-muted/60"
                                                >
                                                    <Checkbox
                                                        disabled={tree.pending}
                                                        checked={checked}
                                                        aria-label={spaceName}
                                                        onCheckedChange={() =>
                                                            handleToggleDraftScope(scope)
                                                        }
                                                    />
                                                    <Database className="h-4 w-4 shrink-0 text-primary" />
                                                    <div
                                                        className="min-w-0 flex-1 cursor-pointer"
                                                        onClick={() =>
                                                            handleToggleDraftScope(scope)
                                                        }
                                                    >
                                                        <div className="truncate text-sm">
                                                            {spaceName}
                                                        </div>
                                                        <div className="truncate text-xs text-muted-foreground">
                                                            {t('build.knowledgeSpace')}
                                                        </div>
                                                    </div>
                                                </div>
                                            );
                                        })}
                                        {searchHits.map((hit) => {
                                            const isFolder = hit.item.file_type === 0;
                                            const scope: KnowledgeSpaceScope = {
                                                space_id: hit.spaceId,
                                                type: isFolder ? 'folder' : 'file',
                                                node_id: hit.item.id,
                                            };
                                            const checked = checkedState(scope);
                                            return (
                                                <div
                                                    key={`search-hit-${hit.spaceId}-${hit.item.id}`}
                                                    className="flex items-center gap-2 rounded px-2 py-1.5 hover:bg-muted/60"
                                                >
                                                    <Checkbox
                                                        disabled={tree.pending}
                                                        checked={checked}
                                                        aria-label={`${hit.item.file_name} (${hit.pathText})`}
                                                        onCheckedChange={() =>
                                                            handleToggleDraftScope(scope)
                                                        }
                                                    />
                                                    {isFolder ? (
                                                        <Folder className="h-4 w-4 shrink-0 text-amber-500" />
                                                    ) : (
                                                        <FileText className="h-4 w-4 shrink-0 text-blue-500" />
                                                    )}
                                                    <div
                                                        className="min-w-0 flex-1 cursor-pointer"
                                                        onClick={() =>
                                                            handleToggleDraftScope(scope)
                                                        }
                                                    >
                                                        <div className="truncate text-sm">
                                                            {hit.item.file_name}
                                                        </div>
                                                        <div className="truncate text-xs text-muted-foreground">
                                                            {hit.pathText}
                                                        </div>
                                                    </div>
                                                </div>
                                            );
                                        })}
                                        {!searching &&
                                            !matchedSpaces.loading &&
                                            matchedSpaces.items.length === 0 &&
                                            searchHits.length === 0 && (
                                                <div className="py-6 text-center text-xs text-muted-foreground">
                                                    {t('build.noMatchingKnowledge')}
                                                </div>
                                            )}
                                    </div>
                                ) : (
                                    <div>
                                        {allSpaces.items.map((space) => {
                                            const spaceId = Number(space.id);
                                            const spaceName = String(space.name ?? '');
                                            const scope: KnowledgeSpaceScope = {
                                                space_id: spaceId,
                                                type: 'space',
                                            };
                                            const checked = checkedState(scope);
                                            const rootKey = treeNodeKey(spaceId, null);
                                            const isExpanded = expandedKeys.has(rootKey);
                                            const childSelectedCount = draftScopes.filter(
                                                (s) =>
                                                    s.space_id === spaceId && s.type !== 'space',
                                            ).length;

                                            return (
                                                <div key={`space-${spaceId}`}>
                                                    <div className="flex items-center gap-1.5 rounded px-2 py-1.5 hover:bg-muted/60">
                                                        <button
                                                            type="button"
                                                            aria-label={`${isExpanded ? t('build.collapseFolder') : t('build.expandFolder')} ${spaceName}`}
                                                            className="flex h-5 w-5 shrink-0 items-center justify-center rounded hover:bg-muted"
                                                            onClick={() =>
                                                                handleToggleExpand(
                                                                    spaceId,
                                                                    null,
                                                                    spaceName,
                                                                )
                                                            }
                                                        >
                                                            {isExpanded ? (
                                                                <ChevronDown className="h-3.5 w-3.5 text-muted-foreground" />
                                                            ) : (
                                                                <ChevronRight className="h-3.5 w-3.5 text-muted-foreground" />
                                                            )}
                                                        </button>
                                                        <Checkbox
                                                            disabled={tree.pending}
                                                            checked={checked}
                                                            aria-label={spaceName}
                                                            onCheckedChange={() =>
                                                                handleToggleDraftScope(scope)
                                                            }
                                                        />
                                                        <Database className="h-4 w-4 shrink-0 text-primary" />
                                                        <span
                                                            className="flex-1 cursor-pointer truncate text-sm"
                                                            onClick={() =>
                                                                handleToggleDraftScope(scope)
                                                            }
                                                        >
                                                            {spaceName}
                                                        </span>
                                                        {childSelectedCount > 0 && (
                                                            <span className="rounded bg-primary/10 px-1.5 py-0.5 text-xs text-primary">
                                                                {childSelectedCount}
                                                            </span>
                                                        )}
                                                    </div>
                                                    {isExpanded &&
                                                        renderChildrenTree(
                                                            spaceId,
                                                            null,
                                                            spaceName,
                                                            1,
                                                        )}
                                                </div>
                                            );
                                        })}
                                        {allSpaces.hasMore && (
                                            <div className="py-1 text-center">
                                                <Button
                                                    variant="link"
                                                    size="sm"
                                                    disabled={allSpaces.loadingMore}
                                                    onClick={() => allSpaces.loadMore()}
                                                >
                                                    {t('build.loadMore')}
                                                </Button>
                                            </div>
                                        )}
                                    </div>
                                )}
                            </div>
                        </>
                    ) : (
                        <>
                            <Input
                                value={qaCandidates.keyword}
                                allowClear
                                placeholder={t('build.searchBaseName')}
                                onChange={(e) => qaCandidates.search(e.target.value)}
                            />
                            <div className="max-h-[360px] overflow-y-auto rounded-md border border-border p-1.5">
                                {qaCandidates.items.map((qa) => {
                                    const id = Number(qa.id);
                                    const name = String(qa.name ?? '');
                                    const checked = draftQaIdSet.has(id);
                                    return (
                                        <div
                                            key={`qa-opt-${id}`}
                                            className="flex items-center gap-2 rounded px-2 py-1.5 hover:bg-muted/60"
                                        >
                                            <Checkbox
                                                checked={checked}
                                                aria-label={name}
                                                onCheckedChange={() =>
                                                    handleToggleDraftQa({ id, name })
                                                }
                                            />
                                            <span
                                                className="flex-1 cursor-pointer truncate text-sm"
                                                onClick={() =>
                                                    handleToggleDraftQa({ id, name })
                                                }
                                            >
                                                {name}
                                            </span>
                                        </div>
                                    );
                                })}
                                {qaCandidates.hasMore && (
                                    <div className="py-1 text-center">
                                        <Button
                                            variant="link"
                                            size="sm"
                                            disabled={qaCandidates.loadingMore}
                                            onClick={() => qaCandidates.loadMore()}
                                        >
                                            {t('build.loadMore')}
                                        </Button>
                                    </div>
                                )}
                            </div>
                        </>
                    )}
                </div>
            </Modal>
        </div>
    );
}
