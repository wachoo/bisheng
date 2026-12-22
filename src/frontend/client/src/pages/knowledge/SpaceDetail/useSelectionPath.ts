import { useQueries } from "@tanstack/react-query";
import { getFolderParentPathApi, type KnowledgeFile, type KnowledgePathItem } from "~/api/knowledge";

type SelectedFile = Pick<KnowledgeFile, "id" | "name" | "parentPath">;

function commonAncestors(paths: KnowledgePathItem[][]) {
    const first = paths[0];
    const difference = first.findIndex(({ id }, i) => paths.some(path => path[i]?.id !== id));
    return difference === -1 ? first : first.slice(0, difference);
}

export function useSelectionPath(
    spaceId: string,
    spaceName: string,
    selectedIds: Set<string>,
    files: SelectedFile[],
) {
    const selected = files.filter(file => selectedIds.has(file.id));
    const unavailable = selected.length !== selectedIds.size || selected.some(file => file.parentPath === null);

    // Older servers omit parent_path. Only these rows may use the existing
    // selection lookup. An explicit null must never trigger an ancestor request.
    const legacy = unavailable ? [] : selected.filter(file => file.parentPath === undefined);
    const queries = useQueries({
        queries: legacy.map(({ id }) => ({
            queryKey: ["folderParentPath", spaceId, id] as const,
            queryFn: () => getFolderParentPathApi(spaceId, id),
            enabled: !!spaceId,
            retry: false,
        })),
    });

    const isLoading = queries.some(query => query.isLoading);
    if (!selected.length || unavailable || queries.some(query => !query.isSuccess)) {
        return { commonPath: [], isLoading };
    }

    const paths: KnowledgePathItem[][] = [];
    let legacyIndex = 0;
    for (const file of selected) {
        let parents = file.parentPath;
        if (parents === undefined) {
            const path = queries[legacyIndex++].data;
            if (!path?.length || path[path.length - 1].id !== file.id) {
                return { commonPath: [], isLoading: false };
            }
            parents = path.slice(0, -1);
        }
        if (!parents) return { commonPath: [], isLoading: false };
        // A selected folder may itself be the ancestor of another selection.
        paths.push(selected.length === 1 ? parents : [...parents, { id: file.id, name: file.name }]);
    }

    return { commonPath: [{ id: "", name: spaceName }, ...commonAncestors(paths)], isLoading };
}
