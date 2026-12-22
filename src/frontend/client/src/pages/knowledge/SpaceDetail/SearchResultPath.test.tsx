import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, renderHook, screen, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { getFolderParentPathApi, type KnowledgeFile } from "~/api/knowledge";
import { SearchResultPath } from "./SearchResultPath";
import { SelectionPathBreadcrumb } from "./SelectionPathBreadcrumb";
import { useSelectionPath } from "./useSelectionPath";

jest.mock("~/hooks", () => ({ useLocalize: () => (key: string) => key }));
jest.mock("~/api/knowledge", () => ({ getFolderParentPathApi: jest.fn() }));
jest.mock("~/utils", () => ({ cn: (...values: string[]) => values.filter(Boolean).join(" ") }));
jest.mock("@bisheng/ui", () => ({ Tooltip: ({ children }: { children: ReactNode }) => children }));

const reports = { id: "4", name: "Reports" };
const past = { id: "5", name: "Past" };
const lookup = jest.mocked(getFolderParentPathApi);
const file = (id: string, parentPath: KnowledgeFile["parentPath"]) =>
  ({ id, name: "Summary", spaceId: "10", parentPath } as KnowledgeFile);
function wrapper({ children }: { children: ReactNode }) {
  return <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>;
}

beforeEach(() => {
  jest.replaceProperty(__APP_ENV__, "BASE_URL", "/workspace");
  lookup.mockReset();
});

it("separates opening the path from selecting or previewing the row", () => {
  const select = jest.fn();
  render(<div onClick={select}><SearchResultPath file={file("6", [reports, past])} /></div>);
  const link = screen.getByRole("link", { name: "Past" });
  expect(link).toHaveAttribute("target", "_blank");
  expect(link).toHaveAttribute("href", "/workspace/knowledge/space/10/folder/5");
  fireEvent.click(link);
  fireEvent.click(screen.getByRole("button", { name: "com_knowledge.show_full_path" }));
  const ancestor = screen.getByRole("link", { name: "Reports" });
  expect(ancestor).toHaveAttribute("href", "/workspace/knowledge/space/10/folder/4");
  fireEvent.click(ancestor);
  expect(select).not.toHaveBeenCalled();
});

it("offers a root link only for an explicit root, and no path in normal browsing", () => {
  const { rerender, container } = render(<SearchResultPath file={file("6", [])} />);
  expect(screen.getByRole("link")).toHaveAttribute("href", "/workspace/knowledge/space/10");
  rerender(<SearchResultPath file={file("6", null)} />);
  expect(screen.queryByRole("link")).toBeNull();
  expect(screen.getByText("com_knowledge.path_unavailable")).toBeVisible();
  rerender(<SearchResultPath file={file("6", undefined)} />);
  expect(container).toBeEmptyDOMElement();
});

it("uses all selected paths, including a selected ancestor, without per-file lookups", () => {
  const files = [file("6", [reports, past]), file("7", [reports]), { ...file("4", []), ...reports }];
  const path = (ids: string[]) => (
    <SelectionPathBreadcrumb spaceId="10" spaceName="Space" displayFiles={files} selectedFiles={new Set(ids)} />
  );
  const { rerender } = render(path(["6"]), { wrapper });
  expect(screen.getByRole("link", { name: "Past" })).toBeVisible();
  rerender(path(["6", "7", "4"]));
  expect(screen.getByRole("link", { name: "Reports" })).toBeVisible();
  expect(screen.queryByText("Past")).toBeNull();
  rerender(path(["6", "8"]));
  expect(screen.queryByRole("link")).toBeNull();
  expect(lookup).not.toHaveBeenCalled();
});

it("does not resolve or infer a root for restricted selections", () => {
  const { result } = renderHook(() => useSelectionPath("10", "Space", new Set(["6", "7"]),
    [file("6", null), file("7", undefined)]), { wrapper });
  expect(result.current.commonPath).toEqual([]);
  expect(lookup).not.toHaveBeenCalled();
});

it("keeps selection navigation for an older server, never treating a failed lookup as the root", async () => {
  lookup.mockResolvedValueOnce([reports, { id: "6", name: "Summary" }]).mockRejectedValueOnce(new Error("missing"));
  const files = [file("6", undefined), file("7", undefined)];
  const { result, rerender } = renderHook(
    (ids: string[]) => useSelectionPath("10", "Space", new Set(ids), files),
    { wrapper, initialProps: ["6"] },
  );
  await waitFor(() => expect(result.current.commonPath).toEqual([{ id: "", name: "Space" }, reports]));
  rerender(["7"]);
  await waitFor(() => expect(result.current.isLoading).toBe(false));
  expect(result.current.commonPath).toEqual([]);
});
