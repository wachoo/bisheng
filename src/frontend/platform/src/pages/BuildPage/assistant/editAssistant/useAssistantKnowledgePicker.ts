import { scopeChecked, useScopeTree, type TreeScope } from '@bisheng/knowledge/scope-tree';
import { useKnowledgeCandidates } from '@/components/bs-comp/selectComponent/useKnowledgeCandidates';
import { listSpaceFolderParents, searchSpaceChildren } from '@/controllers/API/knowledgeFiles';
import {
    listChildren,
    type KnowledgeSpaceChild,
} from '@/controllers/API/knowledgeSpace';
import type { KnowledgeSpaceScope } from '@/types/assistant';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
    formatScopePath,
    getEffectiveSpaceScopes,
    scopeKey,
    syncAssistantKnowledge,
    type AssistantKnowledgeItem,
    type ScopeNodeMeta,
} from './knowledgeScope';

export interface AssistantKnowledgePickerProps {
    allowQa: boolean;
    knowledgeList: AssistantKnowledgeItem[];
    knowledgeSpaceScopes?: KnowledgeSpaceScope[] | null;
    errorKeys?: string[];
    onChange: (next: {
        knowledge_list: AssistantKnowledgeItem[];
        knowledge_space_scopes: KnowledgeSpaceScope[];
    }) => void;
}

interface ChildrenState {
    items: KnowledgeSpaceChild[];
    nextCursor: string | null;
    hasMore: boolean;
    loading: boolean;
    loaded: boolean;
}

interface SearchHit {
    spaceId: number;
    spaceName: string;
    item: KnowledgeSpaceChild;
    pathText: string;
}

export const treeNodeKey = (spaceId: number, parentId: number | null) =>
    `${spaceId}:${parentId ?? 'root'}`;

const nodeMetaKey = (spaceId: number, nodeId: number) => `${spaceId}:${nodeId}`;

export function useAssistantKnowledgePicker({
    allowQa,
    knowledgeList,
    knowledgeSpaceScopes,
    errorKeys = [],
    onChange,
}: AssistantKnowledgePickerProps) {
    const { t } = useTranslation();
    const [open, setOpen] = useState(false);
    const [tab, setTab] = useState<'space' | 'qa'>('space');
    const [draftScopes, setDraftScopes] = useState<KnowledgeSpaceScope[]>([]);
    const [draftQaItems, setDraftQaItems] = useState<AssistantKnowledgeItem[]>([]);
    const [expandedKeys, setExpandedKeys] = useState<Set<string>>(() => new Set());
    const [childrenByKey, setChildrenByKey] = useState<Record<string, ChildrenState>>({});
    const [nodeMeta, setNodeMeta] = useState<Record<string, ScopeNodeMeta>>({});
    const [spaceKeyword, setSpaceKeyword] = useState('');
    const [searchHits, setSearchHits] = useState<SearchHit[]>([]);
    const [searching, setSearching] = useState(false);
    const searchSeqRef = useRef(0);

    const effectiveScopes = useMemo(
        () => getEffectiveSpaceScopes(knowledgeList, knowledgeSpaceScopes),
        [knowledgeList, knowledgeSpaceScopes],
    );
    const savedQaItems = useMemo(
        () => knowledgeList.filter((item) => item.type === 1),
        [knowledgeList],
    );
    const preservedNonManaged = useMemo(
        () => knowledgeList.filter((item) => item.type !== 3 && item.type !== 1),
        [knowledgeList],
    );
    const errorKeySet = useMemo(() => new Set(errorKeys), [errorKeys]);

    // Always load unfiltered visible spaces when modal is open so tree & cross-space search have the full space list.
    const allSpaces = useKnowledgeCandidates('space', open);
    const matchedSpaces = useKnowledgeCandidates('space', open && spaceKeyword.trim().length > 0);
    const qaCandidates = useKnowledgeCandidates('qa', open && allowQa && tab === 'qa');

    const spaceNamesById = useMemo(() => {
        const map = new Map<number, string>();
        for (const item of knowledgeList) {
            if (item.type === 3 && item.name) {
                map.set(item.id, item.name);
            }
        }
        for (const space of allSpaces.items) {
            if (space.id != null && space.name) {
                map.set(Number(space.id), String(space.name));
            }
        }
        for (const space of matchedSpaces.items) {
            if (space.id != null && space.name) {
                map.set(Number(space.id), String(space.name));
            }
        }
        return map;
    }, [knowledgeList, allSpaces.items, matchedSpaces.items]);

    // Sync matchedSpaces keyword with spaceKeyword
    const { keyword: matchedSpacesKeyword, search: searchMatchedSpaces } = matchedSpaces;
    useEffect(() => {
        if (!open) return;
        const next = spaceKeyword.trim();
        if (matchedSpacesKeyword !== next) {
            searchMatchedSpaces(next);
        }
    }, [open, spaceKeyword, matchedSpacesKeyword, searchMatchedSpaces]);

    // Rehydrate display names for saved folder/file scopes on load / reopen.
    useEffect(() => {
        let cancelled = false;
        for (const scope of effectiveScopes) {
            if (!scope.node_id || nodeMeta[nodeMetaKey(scope.space_id, scope.node_id)]) continue;
            const key = nodeMetaKey(scope.space_id, scope.node_id);
            void listSpaceFolderParents(scope.space_id, scope.node_id).then((parts) => {
                if (cancelled || !parts.length) return;
                const name = String(parts[parts.length - 1].file_name);
                const path = [knowledgeList.find((item) => item.id === scope.space_id)?.name,
                    ...parts.map((part) => part.file_name)].filter(Boolean).join(' / ');
                const parentIds = parts.slice(0, -1).map(part => String(part.id));
                setNodeMeta((prev) => ({ ...prev, [key]: { name, path, parentIds } }));
            }).catch(() => {
                // The label falls back to an unavailable item for deleted or inaccessible nodes.
            });
        }
        return () => { cancelled = true; };
    }, [effectiveScopes, knowledgeList, nodeMeta]);

    const cacheChildMeta = useCallback(
        (spaceId: number, items: KnowledgeSpaceChild[], parentPathText: string, parentId: number | null) => {
            if (items.length === 0) return;
            setNodeMeta((prev) => {
                const next = { ...prev };
                for (const item of items) {
                    const key = nodeMetaKey(spaceId, item.id);
                    const parent = parentId ? prev[nodeMetaKey(spaceId, parentId)] : undefined;
                    next[key] = {
                        name: item.file_name,
                        path: parentPathText + ' / ' + item.file_name,
                        parentIds: parentId ? [...(parent?.parentIds ?? []), String(parentId)] : [],
                    };
                }
                return next;
            });
        },
        [],
    );

    const loadNodeChildren = useCallback(
        async (
            spaceId: number,
            parentId: number | null,
            parentPathText: string,
            cursor: string | null = null,
        ) => {
            const key = treeNodeKey(spaceId, parentId);
            setChildrenByKey((prev) => ({
                ...prev,
                [key]: {
                    items: cursor ? (prev[key]?.items ?? []) : [],
                    nextCursor: prev[key]?.nextCursor ?? null,
                    hasMore: prev[key]?.hasMore ?? false,
                    loading: true,
                    loaded: prev[key]?.loaded ?? false,
                },
            }));
            try {
                const res = await listChildren(spaceId, {
                    parent_id: parentId,
                    page_size: 100,
                    cursor,
                });
                const fetched = res?.data ?? [];
                cacheChildMeta(spaceId, fetched, parentPathText, parentId);
                setChildrenByKey((prev) => {
                    const existing = cursor ? (prev[key]?.items ?? []) : [];
                    const seen = new Set(existing.map((i) => i.id));
                    const merged = [...existing, ...fetched.filter((i) => !seen.has(i.id))];
                    return {
                        ...prev,
                        [key]: {
                            items: merged,
                            nextCursor: res?.next_cursor ?? null,
                            hasMore: Boolean(res?.has_more && res?.next_cursor),
                            loading: false,
                            loaded: true,
                        },
                    };
                });
            } catch {
                setChildrenByKey((prev) => ({
                    ...prev,
                    [key]: {
                        items: prev[key]?.items ?? [],
                        nextCursor: prev[key]?.nextCursor ?? null,
                        hasMore: false,
                        loading: false,
                        loaded: false,
                    },
                }));
            }
        },
        [cacheChildMeta],
    );

    const searchableSpacesKey = allSpaces.items
        .map((s) => `${s.id}:${s.name ?? ''}`)
        .join('|');
    const searchableSpacesRef = useRef<{ id: number; name: string }[]>([]);
    searchableSpacesRef.current = allSpaces.items
        .map((s) => ({ id: Number(s.id), name: String(s.name ?? '') }))
        .filter((s) => Number.isSafeInteger(s.id) && s.id > 0);

    // Search files and folders across visible spaces when keyword is non-empty.
    useEffect(() => {
        const keyword = spaceKeyword.trim();
        if (!open || tab !== 'space' || !keyword) {
            searchSeqRef.current += 1;
            setSearchHits((prev) => (prev.length === 0 ? prev : []));
            setSearching(false);
            return;
        }
        const spaces = searchableSpacesRef.current;
        if (spaces.length === 0) {
            setSearchHits((prev) => (prev.length === 0 ? prev : []));
            setSearching(false);
            return;
        }
        const seq = ++searchSeqRef.current;
        setSearching(true);

        void Promise.allSettled(
            spaces.map(async (space) => {
                const res = await searchSpaceChildren(space.id, {
                    keyword,
                    page: 1,
                    page_size: 20,
                    include_path: true,
                });
                return { space, items: res?.data ?? [] };
            }),
        ).then((results) => {
            if (seq !== searchSeqRef.current) return;
            const hits: SearchHit[] = [];
            const metaUpdates: Record<string, ScopeNodeMeta> = {};
            for (const result of results) {
                if (result.status !== 'fulfilled') continue;
                const { space, items } = result.value;
                for (const item of items) {
                    const pathText = formatScopePath(space.name, item.parent_path);
                    const fullPath = formatScopePath(space.name, item.parent_path, item.file_name);
                    hits.push({
                        spaceId: space.id,
                        spaceName: space.name,
                        item,
                        pathText,
                    });
                    metaUpdates[nodeMetaKey(space.id, item.id)] = {
                        name: item.file_name,
                        path: fullPath,
                        parentIds: item.parent_path?.map(part => String(part.id)) ?? [],
                    };
                }
            }
            if (Object.keys(metaUpdates).length > 0) {
                setNodeMeta((prev) => ({ ...prev, ...metaUpdates }));
            }
            setSearchHits(hits);
            setSearching(false);
        });
    }, [open, tab, spaceKeyword, searchableSpacesKey]);

    const handleOpen = () => {
        setDraftScopes(effectiveScopes.map((s) => ({ ...s })));
        setDraftQaItems(savedQaItems.map((q) => ({ ...q })));
        setTab('space');
        setSpaceKeyword('');
        setOpen(true);
    };

    const handleCancel = () => {
        tree.cancel();
        setOpen(false);
    };

    const handleApply = () => {
        onChange(
            syncAssistantKnowledge(
                knowledgeList,
                draftScopes,
                draftQaItems,
                spaceNamesById,
            ),
        );
        setOpen(false);
    };

    const handleRemoveScope = (target: KnowledgeSpaceScope) => {
        const targetKey = scopeKey(target);
        const nextScopes = effectiveScopes.filter((s) => scopeKey(s) !== targetKey);
        onChange(
            syncAssistantKnowledge(
                knowledgeList,
                nextScopes,
                savedQaItems,
                spaceNamesById,
            ),
        );
    };

    const handleRemoveQa = (id: number) => {
        const nextQa = savedQaItems.filter((item) => item.id !== id);
        onChange(
            syncAssistantKnowledge(
                knowledgeList,
                effectiveScopes,
                nextQa,
                spaceNamesById,
            ),
        );
    };

    const handleRemovePreserved = (id: number) => {
        const nextList = knowledgeList.filter((item) => item.id !== id);
        onChange({
            knowledge_list: nextList,
            knowledge_space_scopes: effectiveScopes,
        });
    };

    const handleToggleExpand = (
        spaceId: number,
        parentId: number | null,
        parentPathText: string,
    ) => {
        const key = treeNodeKey(spaceId, parentId);
        setExpandedKeys((prev) => {
            const next = new Set(prev);
            if (next.has(key)) {
                next.delete(key);
            } else {
                next.add(key);
                if (!childrenByKey[key]?.loaded && !childrenByKey[key]?.loading) {
                    void loadNodeChildren(spaceId, parentId, parentPathText);
                }
            }
            return next;
        });
    };

    const tree = useScopeTree(async (spaceId, parentId, cursor) => {
        const page = await listChildren(Number(spaceId), {
            parent_id: parentId ? Number(parentId) : null, page_size: 100, cursor: cursor ?? null,
        });
        return {
            items: page.data.map(item => ({
                id: String(item.id), name: item.file_name, folder: item.file_type === 0,
            })),
            more: Boolean(page.has_more),
            cursor: page.next_cursor,
        };
    });

    const toTreeScope = (scope: KnowledgeSpaceScope): TreeScope => {
        if (!scope.node_id) return { type: 'space' };
        const meta = nodeMeta[nodeMetaKey(scope.space_id, scope.node_id)];
        return { type: scope.type, nodeId: String(scope.node_id), ...meta };
    };

    const selected = (id: number) => draftScopes.filter(item => item.space_id === id).map(toTreeScope);
    const loadedChildren = (id: number) => (parentId?: string): TreeScope[] | undefined => {
        const branch = childrenByKey[treeNodeKey(id, parentId ? Number(parentId) : null)];
        if (!branch?.loaded || branch.loading || branch.hasMore) return;
        return branch.items.map(item => ({
            type: item.file_type === 0 ? 'folder' : 'file', nodeId: String(item.id),
        }));
    };
    const checkedState = (scope: KnowledgeSpaceScope) =>
        scopeChecked(selected(scope.space_id), toTreeScope(scope), loadedChildren(scope.space_id));

    const handleToggleDraftScope = (scope: KnowledgeSpaceScope) => {
        const id = scope.space_id;
        const space = { id: String(id), name: spaceNamesById.get(id) ?? '' };
        void tree.toggle(space, selected(id), toTreeScope(scope), loadedChildren(id), nodes => {
            const updates: Record<string, ScopeNodeMeta> = {};
            const next = draftScopes.filter(item => item.space_id !== id);
            for (const node of nodes) {
                const item: KnowledgeSpaceScope = { space_id: id, type: node.type };
                if (node.nodeId) {
                    item.node_id = Number(node.nodeId);
                    if (node.name) {
                        updates[nodeMetaKey(id, item.node_id)] = {
                            name: node.name, path: node.path, parentIds: node.parentIds,
                        };
                    }
                }
                next.push(item);
            }
            setNodeMeta(prev => ({ ...prev, ...updates }));
            setDraftScopes(next);
        });
    };

    const handleToggleDraftQa = (item: { id: number; name: string }) => {
        setDraftQaItems((prev) => {
            if (prev.some((q) => q.id === item.id)) {
                return prev.filter((q) => q.id !== item.id);
            }
            return [...prev, { id: item.id, name: item.name, type: 1 }];
        });
    };

    const draftQaIdSet = useMemo(
        () => new Set(draftQaItems.map((q) => q.id)),
        [draftQaItems],
    );

    const getScopeDisplayLabel = (scope: KnowledgeSpaceScope): string => {
        const spaceName =
            spaceNamesById.get(scope.space_id) ||
            `${t('references.saved')}: ${scope.space_id}`;
        if (scope.type === 'space') return spaceName;
        const meta = scope.node_id
            ? nodeMeta[nodeMetaKey(scope.space_id, scope.node_id)]
            : undefined;
        if (meta?.path) return meta.path;
        if (meta?.name) return `${spaceName} / ${meta.name}`;
        return `${spaceName} / ${t('build.scopeUnavailableItem', { id: scope.node_id })}`;
    };

    return {
        t, allowQa, open, tab,
        setTab, draftScopes, draftQaItems, expandedKeys,
        setExpandedKeys, childrenByKey, setChildrenByKey, spaceKeyword,
        setSpaceKeyword, searchHits, searching, effectiveScopes,
        savedQaItems, preservedNonManaged, errorKeySet, allSpaces,
        matchedSpaces, qaCandidates, loadNodeChildren, handleOpen,
        handleCancel, handleApply, handleRemoveScope, handleRemoveQa,
        handleRemovePreserved, handleToggleExpand, handleToggleDraftScope, handleToggleDraftQa,
        tree, checkedState, draftQaIdSet, getScopeDisplayLabel,
    };
}
