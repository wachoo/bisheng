import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { FileType, getSpaceChildrenApi, searchSpaceChildrenApi, type KnowledgeFile } from '~/api/knowledge';
import { useVisibleKnowledgeSpaces } from '~/hooks/useVisibleKnowledgeSpaces';

type ChildrenBranch = {
  items: KnowledgeFile[];
  loading: boolean;
  error: boolean;
  hasMore: boolean;
  nextCursor: string | null;
};

type SearchNodeHit = {
  spaceId: string;
  spaceName: string;
  nodeType: 'folder' | 'file';
  nodeId: string;
  name: string;
  parentIds: string[];
  parentPathLabel: string;
  fullPath: string;
  updatedAt?: string;
};

const CHILD_PAGE_SIZE = 100;
const SEARCH_NODE_PAGE_SIZE = 20;

export const branchKey = (spaceId: string, parentId?: string) => `${spaceId}:${parentId ?? 'root'}`;

function buildSearchPath(spaceName: string, item: KnowledgeFile): { parentPathLabel: string; fullPath: string } {
  const segments = [spaceName, ...(item.parentPath?.map(part => part.name).filter(Boolean) ?? [])];
  return {
    parentPathLabel: segments.join(' / '),
    fullPath: [...segments, item.name].join(' / '),
  };
}

export function useKnowledgeTree(debouncedKeyword: string, catalog: ReturnType<typeof useVisibleKnowledgeSpaces>) {
  const allCatalog = useVisibleKnowledgeSpaces({ keyword: '' });
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [branches, setBranches] = useState<Record<string, ChildrenBranch>>({});
  const [searchHits, setSearchHits] = useState<SearchNodeHit[]>([]);
  const [searchingNodes, setSearchingNodes] = useState(false);
  const [searchNodesError, setSearchNodesError] = useState(false);
  const [searchAttempt, setSearchAttempt] = useState(0);
  const searchSeqRef = useRef(0);
  const searchableSpaces = useMemo(() => {
    const byId = new Map<string, { id: string; name: string }>();
    for (const space of [...allCatalog.spaces, ...catalog.spaces]) {
      if (!byId.has(space.id)) byId.set(space.id, { id: space.id, name: space.name });
    }
    return Array.from(byId.values());
  }, [allCatalog.spaces, catalog.spaces]);
  const searchableSpacesKey = searchableSpaces.map(space => `${space.id}:${space.name}`).join('\0');
  const searchableSpacesRef = useRef(searchableSpaces);
  searchableSpacesRef.current = searchableSpaces;

  const loadChildren = useCallback(async (spaceId: string, parentId?: string, cursor?: string | null) => {
    const key = branchKey(spaceId, parentId);
    setBranches(current => ({
      ...current,
      [key]: {
        items: cursor ? (current[key]?.items ?? []) : [],
        loading: true,
        error: false,
        hasMore: current[key]?.hasMore ?? false,
        nextCursor: current[key]?.nextCursor ?? null,
      },
    }));
    try {
      const page = await getSpaceChildrenApi({
        space_id: spaceId,
        parent_id: parentId,
        cursor: cursor ?? undefined,
        page_size: CHILD_PAGE_SIZE,
      });
      setBranches(current => {
        const existing = cursor ? (current[key]?.items ?? []) : [];
        const seen = new Set(existing.map(item => `${item.type}:${item.id}`));
        const merged = [...existing, ...page.data.filter(item => !seen.has(`${item.type}:${item.id}`))];
        return {
          ...current,
          [key]: {
            items: merged,
            loading: false,
            error: false,
            hasMore: page.has_more,
            nextCursor: page.next_cursor,
          },
        };
      });
    } catch {
      setBranches(current => ({
        ...current,
        [key]: {
          items: current[key]?.items ?? [],
          loading: false,
          error: true,
          hasMore: current[key]?.hasMore ?? false,
          nextCursor: current[key]?.nextCursor ?? null,
        },
      }));
    }
  }, []);

  const handleToggleExpand = (spaceId: string, parentId?: string) => {
    const key = branchKey(spaceId, parentId);
    const nextOpen = !expanded[key];
    setExpanded(current => ({ ...current, [key]: nextOpen }));
    if (nextOpen && !branches[key]) {
      void loadChildren(spaceId, parentId);
    }
  };

  useEffect(() => {
    const query = debouncedKeyword.trim();
    const targetSpaces = searchableSpacesRef.current;
    if (!query || !targetSpaces.length) {
      setSearchHits([]);
      setSearchingNodes(false);
      setSearchNodesError(false);
      return;
    }
    const seq = ++searchSeqRef.current;
    let active = true;
    setSearchingNodes(true);
    setSearchNodesError(false);
    Promise.allSettled(
      targetSpaces.map(async space => {
        const res = await searchSpaceChildrenApi({
          space_id: space.id,
          keyword: query,
          include_path: true,
          page: 1,
          page_size: SEARCH_NODE_PAGE_SIZE,
        });
        return res.data.map<SearchNodeHit>(item => {
          const { parentPathLabel, fullPath } = buildSearchPath(space.name, item);
          return {
            spaceId: space.id,
            spaceName: space.name,
            nodeType: item.type === FileType.FOLDER ? 'folder' : 'file',
            nodeId: item.id,
            name: item.name,
            parentIds: item.parentPath?.map(part => part.id) ?? [],
            parentPathLabel,
            fullPath,
            updatedAt: item.updatedAt,
          };
        });
      }),
    ).then(results => {
      if (!active || seq !== searchSeqRef.current) return;
      const hits: SearchNodeHit[] = [];
      let hadError = false;
      for (const result of results) {
        if (result.status === 'fulfilled') hits.push(...result.value);
        else hadError = true;
      }
      setSearchHits(hits);
      setSearchNodesError(hadError && hits.length === 0);
      setSearchingNodes(false);
    });
    return () => { active = false; };
  }, [debouncedKeyword, searchableSpacesKey, searchAttempt]);

  return {
    expanded, branches, searchHits, searchingNodes, searchNodesError,
    setSearchAttempt, loadChildren, handleToggleExpand,
  };
}
