import type { SelectedOrgKb } from '~/store/modeltype';

export const MAX_CONVERSATION_KNOWLEDGE_SPACES = 50;

/** A configured knowledge base as the workbench config sends it (F005). */
export interface ConfiguredKnowledge {
    id: string | number;
    name: string;
    show_in_composer?: boolean;
}

function canonicalSpaceId(value: unknown): string | undefined {
    if (typeof value !== 'string' && typeof value !== 'number') return undefined;
    const text = String(value).trim();
    const id = Number(text);
    return /^\d+$/.test(text) && Number.isSafeInteger(id) && id > 0 ? String(id) : undefined;
}

/** The F118 document-space conversion retained the IDs used by the old org picker. */
export function normalizeConversationKnowledge(items: SelectedOrgKb[]): SelectedOrgKb[] {
    const byId = new Map<string, SelectedOrgKb>();
    for (const item of items) {
        if ((item?.type !== 'space' && item?.type !== 'org') || typeof item.name !== 'string') continue;
        const id = canonicalSpaceId(item.id);
        if (!id) continue;
        const previous = byId.get(id);
        if (!previous || (item.type === 'space' && (previous.type === 'org' || (item.tag && !previous.tag)))) {
            byId.set(id, item);
        }
    }
    return Array.from(byId, ([id, item]) =>
        item.type === 'space' && item.id === id ? item : { ...item, id, type: 'space' },
    );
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
}

/**
 * Split the selected spaces into the ones the composer shows as tags and
 * the configured ones the admin hid from it. Hidden ones stay selected and are sent;
 * they still appear checked in the "+" menu. The rule comes from the current config
 * only, so the stored selection never carries a display flag (design decision 10).
 * Explicit tag filters stay visible so the user can remove them.
 */
export function splitComposerKnowledge<T extends Selection>(
    selected: T[],
    configured: ConfiguredKnowledge[] | undefined,
): { visible: T[]; hidden: T[] } {
    const hiddenIds = new Set(
        (configured ?? []).filter((kb) => kb.show_in_composer === false).map((kb) => canonicalSpaceId(kb.id)),
    );
    if (!hiddenIds.size) return { visible: selected, hidden: [] };
    const visible: T[] = [];
    const hidden: T[] = [];
    selected.forEach((item) => {
        (item.type === 'space' && !item.tag && hiddenIds.has(String(item.id)) ? hidden : visible).push(item);
    });
    return { visible, hidden };
}
