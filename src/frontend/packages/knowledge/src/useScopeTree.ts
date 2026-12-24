import { useRef, useState } from 'react';

export type TreeScope = {
  type: 'space' | 'folder' | 'file';
  nodeId?: string;
  name?: string;
  path?: string;
  parentIds?: string[];
};

type ChildPage = {
  items: { id: string; name: string; folder: boolean }[];
  more: boolean;
  cursor?: string | null;
};

function covers(parent: TreeScope, child: TreeScope) {
  if (parent.type === 'space') return true;
  if (parent.type === child.type && parent.nodeId === child.nodeId) return true;
  if (parent.type !== 'folder' || !parent.nodeId) return false;
  if (child.parentIds) return child.parentIds.includes(parent.nodeId);
  // Older saved selections only include the display path.
  return Boolean(parent.path && child.path?.startsWith(parent.path + ' / '));
}

type LoadedChildren = (id?: string) => TreeScope[] | undefined;

function fullySelected(selected: TreeScope[], node: TreeScope, children: LoadedChildren): boolean {
  if (selected.some(item => item.type === node.type && item.nodeId === node.nodeId)) return true;
  const id = node.nodeId;
  if (node.type === 'file' || (id && !selected.some(item => item.parentIds?.includes(id)))) return false;
  const items = children(node.nodeId);
  return !!items?.length && items.every(item => fullySelected(selected, item, children));
}

export function scopeChecked(selected: TreeScope[], target: TreeScope, children: LoadedChildren) {
  if (selected.some(item => covers(item, target))) return true;
  if (!selected.some(item => covers(target, item))) return false;
  return fullySelected(selected, target, children) ? true : 'indeterminate' as const;
}

// Break a covering selection into unaffected siblings along the excluded path.
// Keep sibling folders recursive, including descendants added in the future.
export function useScopeTree(
  readPage: (spaceId: string, parentId?: string, cursor?: string) => Promise<ChildPage>,
) {
  const [pending, setPending] = useState(false);
  const [failed, setFailed] = useState(false);
  const revision = useRef(0);

  function cancel() {
    revision.current++;
    setPending(false);
    setFailed(false);
  }

  async function toggle(
    space: { id: string; name: string },
    selected: TreeScope[],
    target: TreeScope,
    children: LoadedChildren,
    apply: (next: TreeScope[]) => void,
  ) {
    if (pending) return;
    setFailed(false);
    const ancestors = selected.filter(item => covers(item, target));
    const covering = ancestors.find(item => item.type === 'space') ??
      ancestors.find(item => ancestors.every(other => covers(item, other))) ?? ancestors[0];
    const remaining = selected.filter(item => !covers(target, item) && !(covering && covers(covering, item)));
    if (!covering) {
      return apply(scopeChecked(selected, target, children) === true ? remaining : [...remaining, target]);
    }
    if (covers(target, covering)) return apply(remaining);

    const token = ++revision.current;
    setPending(true);
    try {
      const parents = target.parentIds ?? [];
      const start = covering.nodeId ? parents.indexOf(covering.nodeId) + 1 : 0;
      if (covering.type === 'folder' && !start) throw new Error('Missing parent path');
      let path = covering.type === 'space' ? space.name : covering.path;
      for (let level = start; level <= parents.length; level++) {
        const excluded = parents[level] ?? target.nodeId;
        const seen = new Set<string>();
        const cursors = new Set<string>();
        let cursor: string | undefined;
        let nextPath: string | undefined;
        do {
          const page = await readPage(space.id, parents[level - 1], cursor);
          if (revision.current !== token) return;
          for (const item of page.items) {
            if (seen.has(item.id)) continue;
            seen.add(item.id);
            const childPath = path ? path + ' / ' + item.name : item.name;
            if (item.id === excluded) {
              nextPath = childPath;
              continue;
            }
            remaining.push({
              type: item.folder ? 'folder' : 'file', nodeId: item.id, name: item.name,
              path: childPath, parentIds: parents.slice(0, level),
            });
          }
          if (!page.more) break;
          if (!page.cursor || cursors.has(page.cursor)) throw new Error('Invalid child cursor');
          cursor = page.cursor;
          cursors.add(cursor);
        } while (cursor);
        if (!nextPath) throw new Error('Selection path changed');
        path = nextPath;
      }
      apply(remaining);
    } catch {
      if (revision.current === token) setFailed(true);
    } finally {
      if (revision.current === token) setPending(false);
    }
  }

  return { pending, failed, toggle, cancel };
}
