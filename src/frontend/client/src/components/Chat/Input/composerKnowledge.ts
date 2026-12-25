import type { KnowledgeScopeNode, SelectedOrgKb } from '~/store/modeltype';

export const MAX_CONVERSATION_KNOWLEDGE_SPACES = 50;

export type KnowledgeSpaceScopePayload =
    | { space_id: number; type: 'space' }
    | { space_id: number; type: 'folder' | 'file'; node_id: number };

/** A configured knowledge base as the workbench config sends it (F005). */
export interface ConfiguredKnowledge {
    id: string | number;
    name: string;
    show_in_composer?: boolean;
}

function canonicalPositiveId(value: unknown): string | undefined {
    if (typeof value !== 'string' && typeof value !== 'number') return undefined;
    const text = String(value).trim();
    const id = Number(text);
    return /^\d+$/.test(text) && Number.isSafeInteger(id) && id > 0 ? String(id) : undefined;
}

export function normalizeKnowledgeScopes(scopes: KnowledgeScopeNode[] | undefined): KnowledgeScopeNode[] | undefined {
    if (!Array.isArray(scopes) || scopes.length === 0) return undefined;
    const byKey = new Map<string, KnowledgeScopeNode>();
    for (const scope of scopes) {
        if (!scope || (scope.type !== 'space' && scope.type !== 'folder' && scope.type !== 'file')) continue;
        if (scope.type === 'space') {
            if (!byKey.has('space')) byKey.set('space', { type: 'space' });
            continue;
        }
        const nodeId = canonicalPositiveId(scope.nodeId);
        if (!nodeId) continue;
        const key = `${scope.type}:${nodeId}`;
        const prev = byKey.get(key);
        byKey.set(key, {
            type: scope.type,
            nodeId,
            ...(Array.isArray(scope.parentIds) ? { parentIds: scope.parentIds.map(String) } : {}),
            ...(scope.name || prev?.name ? { name: scope.name || prev?.name } : {}),
            ...(scope.path || prev?.path ? { path: scope.path || prev?.path } : {}),
        });
    }
    return byKey.size > 0 ? Array.from(byKey.values()) : undefined;
}

export function hasExplicitNodeScopes(item: { scopes?: KnowledgeScopeNode[] } | undefined): boolean {
    return Boolean(item?.scopes?.some((scope) => scope.type === 'folder' || scope.type === 'file'));
}

export function isWholeSpaceSelected(item: { scopes?: KnowledgeScopeNode[] } | undefined): boolean {
    return Boolean(item && (!item.scopes?.length || item.scopes.some((scope) => scope.type === 'space')));
}

/** The F118 document-space conversion retained the IDs used by the old org picker. */
export function normalizeConversationKnowledge(items: SelectedOrgKb[]): SelectedOrgKb[] {
    const byId = new Map<string, SelectedOrgKb>();
    for (const item of items) {
        if ((item?.type !== 'space' && item?.type !== 'org') || typeof item.name !== 'string') continue;
        const id = canonicalPositiveId(item.id);
        if (!id) continue;
        const scopes = normalizeKnowledgeScopes(item.scopes);
        if (item.scopes !== undefined && !scopes) continue;
        const normalized: SelectedOrgKb = { ...item, id, type: 'space', scopes };
        const previous = byId.get(id);
        if (!previous) {
            byId.set(id, normalized);
            continue;
        }
        const mergedScopes = normalizeKnowledgeScopes([
            ...(previous.scopes ?? []),
            ...(normalized.scopes ?? []),
        ]);
        const preferIncoming = item.type === 'space' && (previous.type === 'org' || (item.tag && !previous.tag));
        const base = preferIncoming ? normalized : previous;
        const tag = base.tag ?? (preferIncoming ? previous.tag : normalized.tag);
        const merged: SelectedOrgKb = {
            ...base,
            id,
            type: 'space',
            ...(tag ? { tag } : {}),
            ...(mergedScopes ? { scopes: mergedScopes } : {}),
        };
        if (!mergedScopes) delete merged.scopes;
        byId.set(id, merged);
    }
    return Array.from(byId.values());
}

/** Build the explicit knowledge_space_scopes protocol array ([] means zero spaces). */
export function buildKnowledgeSpaceScopes(items: SelectedOrgKb[]): KnowledgeSpaceScopePayload[] {
    const scopes: KnowledgeSpaceScopePayload[] = [];
    for (const item of normalizeConversationKnowledge(items)) {
        const space_id = Number(item.id);
        for (const scope of item.scopes ?? [{ type: 'space' as const }]) {
            if (scope.type === 'space') {
                scopes.push({ space_id, type: 'space' });
            } else {
                scopes.push({ space_id, type: scope.type, node_id: Number(scope.nodeId) });
            }
        }
    }
    return scopes;
}

export function formatKnowledgeSelectionLabel(
    item: Pick<SelectedOrgKb, 'id' | 'name' | 'scopes'>,
): string {
    const baseName = String(item.name || item.id);
    if (!hasExplicitNodeScopes(item)) return baseName;
    const scopes = item.scopes ?? [];
    if (scopes.length === 1) {
        const only = scopes[0];
        if (only.path) return only.path;
        if (only.name) return `${baseName} / ${only.name}`;
    }
    return `${baseName} (${scopes.length})`;
}

/**
 * A new chat starts with the configured spaces the server made visible to the user
 * when automatic selection is enabled.
 */
export function configuredKnowledgeDefaults(
    config: { orgKbs?: ConfiguredKnowledge[]; knowledgeBase?: { enabled?: boolean } } | undefined,
): SelectedOrgKb[] {
    if (config?.knowledgeBase?.enabled === false) return [];
    return normalizeConversationKnowledge(
        (config?.orgKbs ?? []).map((kb) => ({ id: String(kb.id), name: kb.name, type: 'space' })),
    );
}

interface Selection {
    id: string | number;
    type?: string;
    tag?: SelectedOrgKb['tag'];
    scopes?: KnowledgeScopeNode[];
}

/**
 * Split the selected spaces into the ones the composer shows as tags and
 * the configured ones the admin hid from it. Hidden ones stay selected and are sent;
 * they still appear checked in the "+" menu. The rule comes from the current config
 * only, so the stored selection never carries a display flag (design decision 10).
 * Explicit tag filters and folder/file scopes stay visible so the user can remove them.
 */
export function splitComposerKnowledge<T extends Selection>(
    selected: T[],
    configured: ConfiguredKnowledge[] | undefined,
): { visible: T[]; hidden: T[] } {
    const hiddenIds = new Set(
        (configured ?? []).filter((kb) => kb.show_in_composer === false).map((kb) => canonicalPositiveId(kb.id)),
    );
    if (!hiddenIds.size) return { visible: selected, hidden: [] };
    const visible: T[] = [];
    const hidden: T[] = [];
    selected.forEach((item) => {
        (item.type === 'space' && !item.tag && !hasExplicitNodeScopes(item) && hiddenIds.has(String(item.id)) ? hidden : visible).push(item);
    });
    return { visible, hidden };
}
