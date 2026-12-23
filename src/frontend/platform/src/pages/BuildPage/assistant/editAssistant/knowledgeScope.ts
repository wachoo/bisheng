import type { AssistantDetail, KnowledgeSpaceScope } from '@/types/assistant';

export type AssistantKnowledgeItem = NonNullable<AssistantDetail['knowledge_list']>[number];

export interface ScopeNodeMeta {
    name: string;
    path?: string;
    parentIds?: string[];
}

const isPositiveInt = (value: unknown): value is number =>
    typeof value === 'number' && Number.isSafeInteger(value) && value > 0;

export function scopeKey(scope: KnowledgeSpaceScope): string {
    return scope.type === 'space'
        ? `space:${scope.space_id}`
        : `${scope.type}:${scope.space_id}:${scope.node_id}`;
}

export function normalizeScope(scope: KnowledgeSpaceScope): KnowledgeSpaceScope | null {
    if (!isPositiveInt(scope.space_id)) return null;
    if (scope.type === 'space') {
        return { space_id: scope.space_id, type: 'space' };
    }
    if ((scope.type === 'folder' || scope.type === 'file') && isPositiveInt(scope.node_id)) {
        return { space_id: scope.space_id, type: scope.type, node_id: scope.node_id };
    }
    return null;
}

export function dedupeScopes(scopes: KnowledgeSpaceScope[]): KnowledgeSpaceScope[] {
    const seen = new Set<string>();
    const result: KnowledgeSpaceScope[] = [];
    for (const raw of scopes) {
        const normalized = normalizeScope(raw);
        if (!normalized) continue;
        const key = scopeKey(normalized);
        if (seen.has(key)) continue;
        seen.add(key);
        result.push(normalized);
    }
    return result;
}

/**
 * Derive effective knowledge space scopes.
 * - Explicit array (including []) is authoritative.
 * - null / undefined falls back to legacy whole-space entries (type === 3) in knowledge_list.
 */
export function getEffectiveSpaceScopes(
    knowledgeList: AssistantKnowledgeItem[] | undefined,
    knowledgeSpaceScopes: KnowledgeSpaceScope[] | null | undefined,
): KnowledgeSpaceScope[] {
    if (Array.isArray(knowledgeSpaceScopes)) {
        return dedupeScopes(knowledgeSpaceScopes);
    }
    const derived: KnowledgeSpaceScope[] = [];
    for (const item of knowledgeList ?? []) {
        if (item.type === 3 && isPositiveInt(item.id)) {
            derived.push({ space_id: item.id, type: 'space' });
        }
    }
    return dedupeScopes(derived);
}

/**
 * Sync knowledge_list and top-level knowledge_space_scopes after editing space or QA selections.
 * Preserves historical document (type === 0) and unknown/hidden (type === undefined) items.
 */
export function syncAssistantKnowledge(
    currentKnowledgeList: AssistantKnowledgeItem[],
    nextSpaceScopes: KnowledgeSpaceScope[],
    nextQaItems: AssistantKnowledgeItem[],
    spaceNamesById: ReadonlyMap<number, string>,
): {
    knowledge_list: AssistantKnowledgeItem[];
    knowledge_space_scopes: KnowledgeSpaceScope[];
} {
    const cleanScopes = dedupeScopes(nextSpaceScopes);
    const preservedNonManaged = currentKnowledgeList.filter(
        (item) => item.type !== 3 && item.type !== 1,
    );
    const existingSpacesById = new Map<number, AssistantKnowledgeItem>();
    for (const item of currentKnowledgeList) {
        if (item.type === 3) {
            existingSpacesById.set(item.id, item);
        }
    }

    const spaceIds: number[] = [];
    const seenSpaceIds = new Set<number>();
    for (const scope of cleanScopes) {
        if (!seenSpaceIds.has(scope.space_id)) {
            seenSpaceIds.add(scope.space_id);
            spaceIds.push(scope.space_id);
        }
    }

    const spaceItems: AssistantKnowledgeItem[] = spaceIds.map((spaceId) => {
        const existing = existingSpacesById.get(spaceId);
        if (existing) return existing;
        return {
            id: spaceId,
            name: spaceNamesById.get(spaceId) ?? '',
            type: 3,
        };
    });

    const qaItems: AssistantKnowledgeItem[] = [];
    const seenQaIds = new Set<number>();
    for (const item of nextQaItems) {
        if (!seenQaIds.has(item.id)) {
            seenQaIds.add(item.id);
            qaItems.push({ ...item, type: 1 });
        }
    }

    return {
        knowledge_list: [...preservedNonManaged, ...spaceItems, ...qaItems],
        knowledge_space_scopes: cleanScopes,
    };
}

export function formatScopePath(
    spaceName: string,
    parentPath?: { id: number; name: string }[] | null,
    itemName?: string,
): string {
    const parts: string[] = [];
    if (spaceName) parts.push(spaceName);
    for (const seg of parentPath ?? []) {
        if (seg?.name) parts.push(seg.name);
    }
    if (itemName) parts.push(itemName);
    return parts.join(' / ');
}
