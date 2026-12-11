import type { TreeDepartmentSelectProps } from "@/components/bs-comp/department";
import type { AssetDepartmentChoice } from "@/controllers/API/companyBoards";
import type { DepartmentTreeNode } from "@/types/api/department";

export function assetDepartmentTree(
  departments: AssetDepartmentChoice[],
  scopeTenant?: number | null,
): NonNullable<TreeDepartmentSelectProps["dataSource"]> {
  const choices = new Map(departments.filter(department => Number.isSafeInteger(department.id) && department.id > 0)
    .map(department => [department.id, department]));
  const nodes = new Map<number, DepartmentTreeNode>();
  const layers = new Map<number | null, DepartmentTreeNode[]>();
  for (const [id, choice] of choices) {
    const parent = choice.parent_id == null ? undefined : choices.get(choice.parent_id);
    const prefix = parent ? parent.name + " / " : "";
    // A missing parent or a path inconsistent with its parent leaves the active department selectable at the root.
    const nested = prefix !== "" && choice.name.startsWith(prefix);
    const parentId = nested && parent ? parent.id : null;
    const node: DepartmentTreeNode = {
      id, dept_id: String(id), name: nested ? choice.name.slice(prefix.length) : choice.name,
      parent_id: parentId, path: "", sort_order: nodes.size, source: "", status: "active",
      is_tenant_root: false, mounted_tenant_id: null, children: [],
    };
    nodes.set(id, node);
    const layer = layers.get(parentId);
    if (layer) layer.push(node);
    else layers.set(parentId, [node]);
  }
  for (const node of nodes.values()) node.has_children = layers.has(node.id);

  const prune = (matched: Set<number>) => {
    const visible = new Set<number>();
    for (const id of matched) {
      let current = nodes.get(id);
      while (current && !visible.has(current.id)) {
        visible.add(current.id);
        current = current.parent_id == null ? undefined : nodes.get(current.parent_id);
      }
    }
    const branch = (parentId: number | null): DepartmentTreeNode[] => (layers.get(parentId) ?? [])
      .filter(node => visible.has(node.id))
      .map(node => ({ ...node, matched: matched.has(node.id), children: branch(node.id) }));
    return { roots: branch(null), total_matches: matched.size, truncated: false };
  };

  return {
    cacheKey: `asset-department:${scopeTenant ?? "home"}:${JSON.stringify(departments)}`,
    fetchChildren: async parentId => layers.get(parentId) ?? [],
    fetchSearch: async keyword => {
      const needle = keyword.trim().toLocaleLowerCase();
      const matches = new Set<number>();
      for (const [id, choice] of choices) {
        if (choice.name.toLocaleLowerCase().includes(needle)) matches.add(id);
      }
      return prune(matches);
    },
    fetchPathTree: async id => prune(nodes.has(id) ? new Set([id]) : new Set()),
  };
}
