import type { KnowledgeFile } from "~/api/knowledge";
import { useLocalize } from "~/hooks";
import { FolderPathLinks } from "./SearchResultPath";
import { useSelectionPath } from "./useSelectionPath";

interface SelectionPathBreadcrumbProps {
  spaceId: string;
  spaceName: string;
  selectedFiles: Set<string>;
  displayFiles: KnowledgeFile[];
}

export function SelectionPathBreadcrumb({
  spaceId,
  spaceName,
  selectedFiles,
  displayFiles,
}: SelectionPathBreadcrumbProps) {
  const localize = useLocalize();
  const { commonPath, isLoading } = useSelectionPath(spaceId, spaceName, selectedFiles, displayFiles);

  return (
    <div className="flex items-baseline gap-2 text-xs leading-5 text-text-3" role="status">
      <span className="shrink-0">
        {selectedFiles.size === 1
          ? localize("com_knowledge.item_location")
          : localize("com_knowledge.common_location")}
      </span>
      {isLoading ? localize("com_knowledge.loading_path") : commonPath.length > 0 ? (
        <FolderPathLinks spaceId={spaceId} path={commonPath} />
      ) : localize("com_knowledge.path_unavailable")}
    </div>
  );
}
