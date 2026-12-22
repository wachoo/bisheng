import { Fragment } from "react";
import { Folder } from "lucide-react";
import { Tooltip } from "@bisheng/ui";
import type { KnowledgeFile, KnowledgePathItem } from "~/api/knowledge";
import { Popover, PopoverContent, PopoverTrigger } from "~/components/ui/Popover";
import { useLocalize } from "~/hooks";

function folderHref(spaceId: string, folderId: string) {
  const root = `${__APP_ENV__.BASE_URL}/knowledge/space/${encodeURIComponent(spaceId)}`;
  return folderId ? `${root}/folder/${encodeURIComponent(folderId)}` : root;
}

export function FolderPathLinks({ spaceId, path }: { spaceId: string; path: KnowledgePathItem[] }) {
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-x-1 gap-y-0.5 text-text-2">
      {path.map(({ id, name }, index) => (
        <Fragment key={id}>
          {index > 0 && <span aria-hidden className="text-text-3">/</span>}
          <a
            href={folderHref(spaceId, id)}
            target="_blank"
            rel="noopener noreferrer"
            className="break-all hover:text-blue-500 hover:underline"
          >
            {name}
          </a>
        </Fragment>
      ))}
    </div>
  );
}

export function SearchResultPath({ file }: { file: Pick<KnowledgeFile, "spaceId" | "parentPath"> }) {
  const localize = useLocalize();
  const { parentPath: path, spaceId } = file;
  if (path === undefined) return null;
  if (path === null) {
    return <span className="truncate text-xs leading-5 text-text-3">{localize("com_knowledge.path_unavailable")}</span>;
  }

  const parent = path[path.length - 1] ?? { id: "", name: localize("com_knowledge.root_dir") };
  const prefix = path.slice(0, -1).map(item => item.name).join(" / ");
  const fullPath = prefix ? `${prefix} / ${parent.name}` : parent.name;
  return (
    <div
      className="flex min-w-0 items-center gap-1 self-start max-w-full text-xs leading-5 text-text-2"
      onClick={event => event.stopPropagation()}
      onPointerDown={event => event.stopPropagation()}
    >
      <Popover>
        <PopoverTrigger asChild>
          <button
            type="button"
            aria-label={localize("com_knowledge.show_full_path")}
            className="flex min-w-5 items-center gap-1 rounded hover:text-blue-500"
          >
            <Folder aria-hidden className="size-3.5 shrink-0" />
            {prefix && <span className="truncate">{prefix}</span>}
          </button>
        </PopoverTrigger>
        <PopoverContent
          aria-label={localize("com_knowledge.show_full_path")}
          align="start"
          collisionPadding={12}
          className="max-h-[50vh] max-w-[calc(100vw-24px)] overflow-y-auto bg-white p-3 text-sm"
        >
          <FolderPathLinks spaceId={spaceId} path={path.length ? path : [parent]} />
        </PopoverContent>
      </Popover>
      {prefix && <span aria-hidden>/</span>}
      <Tooltip content={fullPath}>
        <a
          href={folderHref(spaceId, parent.id)}
          target="_blank"
          rel="noopener noreferrer"
          draggable={false}
          className="max-w-[75%] shrink-0 truncate hover:text-blue-500 hover:underline"
        >
          {parent.name}
        </a>
      </Tooltip>
    </div>
  );
}
