import {
    buildKnowledgeSpaceScopes,
    configuredKnowledgeDefaults,
    formatKnowledgeSelectionLabel,
    normalizeConversationKnowledge,
    splitComposerKnowledge,
} from './composerKnowledge';

const space = (id: string) => ({ id, name: `space ${id}`, type: 'space' });

it('keeps every selection visible when nothing is hidden', () => {
    const selected = [space('1'), space('2')];

    expect(splitComposerKnowledge(selected, [{ id: 1, name: 'A' }, { id: 2, name: 'B', show_in_composer: true }])).toEqual({
        visible: selected,
        hidden: [],
    });
    expect(splitComposerKnowledge(selected, undefined).hidden).toEqual([]);
});

it('moves configured knowledge bases hidden from the composer out of the tags', () => {
    const selected = [space('1'), space('2'), space('3')];

    const { visible, hidden } = splitComposerKnowledge(selected, [{ id: 2, name: 'B', show_in_composer: false }]);

    expect(visible.map((kb) => kb.id)).toEqual(['1', '3']);
    expect(hidden.map((kb) => kb.id)).toEqual(['2']);
});

it('hides a configured space tag using the ID of the canonical space unless narrowed to a child scope', () => {
    const selected = space('2');

    const { visible, hidden } = splitComposerKnowledge([selected], [{ id: 2, name: 'B', show_in_composer: false }]);

    expect(visible).toEqual([]);
    expect(hidden).toEqual([selected]);

    const narrowed = { ...selected, scopes: [{ type: 'folder' as const, nodeId: '42', name: 'Policies' }] };
    expect(splitComposerKnowledge([narrowed], [{ id: 2, name: 'B', show_in_composer: false }])).toEqual({
        visible: [narrowed],
        hidden: [],
    });
});

it('preselects valid configured spaces in order, including spaces hidden from the composer', () => {
    const config = { orgKbs: [
        { id: 1, name: 'A' }, { id: 2, name: 'B', show_in_composer: false },
        { id: '01', name: 'Duplicate A' }, { id: 'garbage', name: 'Invalid' }, { id: 0, name: 'Zero' },
    ] };

    expect(configuredKnowledgeDefaults(config)).toEqual([
        { id: '1', name: 'A', type: 'space' },
        { id: '2', name: 'B', type: 'space' },
    ]);
    expect(configuredKnowledgeDefaults({ ...config, knowledgeBase: { enabled: false } })).toEqual([]);
    expect(configuredKnowledgeDefaults(undefined)).toEqual([]);
});

it('builds explicit knowledge_space_scopes including empty arrays and deduplicated nodes', () => {
    expect(buildKnowledgeSpaceScopes([])).toEqual([]);
    expect(buildKnowledgeSpaceScopes([
        {
            id: '1',
            name: 'Finance',
            type: 'space',
            scopes: [
                { type: 'folder', nodeId: '42', name: 'Policies' },
                { type: 'file', nodeId: '63', name: 'Travel.pdf' },
                { type: 'folder', nodeId: '42', name: 'Duplicate' },
            ],
        },
        { id: '2', name: 'Product', type: 'space' },
    ])).toEqual([
        { space_id: 1, type: 'folder', node_id: 42 },
        { space_id: 1, type: 'file', node_id: 63 },
        { space_id: 2, type: 'space' },
    ]);
});

it('keeps file paths for single and multiple selections', () => {
    const file = { type: 'file' as const, nodeId: '11', path: 'Finance / Rules / Expense.pdf' };
    const item = { id: '1', name: 'Finance', type: 'space' as const, scopes: [file] };
    expect(formatKnowledgeSelectionLabel(item)).toBe(file.path);
    expect(formatKnowledgeSelectionLabel({ ...item, scopes: [file, { type: 'folder', nodeId: '12' }] })).toBe('Finance (2)');
});

it('normalizes persisted scopes and drops invalid node ids', () => {
    const normalized = normalizeConversationKnowledge([{
        id: '01',
        name: 'Finance',
        type: 'space',
        scopes: [
            { type: 'folder', nodeId: '042', name: 'Rules' },
            { type: 'file', nodeId: 'bad', name: 'Broken' },
            { type: 'file', nodeId: '0', name: 'Zero' },
        ],
    }]);
    expect(normalized).toEqual([{
        id: '1',
        name: 'Finance',
        type: 'space',
        scopes: [{ type: 'folder', nodeId: '42', name: 'Rules' }],
    }]);
});

it('never promotes empty or invalid saved nodes to a whole space', () => {
    expect(buildKnowledgeSpaceScopes([
        { id: '1', name: 'Empty', type: 'space', scopes: [] },
        { id: '2', name: 'Invalid', type: 'space', scopes: [{ type: 'file', nodeId: '0' }] },
    ])).toEqual([]);
});
