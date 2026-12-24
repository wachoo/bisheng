import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { PlatformReleaseSettings } from "./PlatformReleaseSettings";
import { locationContext } from "@/contexts/locationContext";

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  save: vi.fn(),
  error: vi.fn(),
  toast: vi.fn(),
  reload: vi.fn(),
}));

vi.mock("@/controllers/API/platformReleaseNote", () => ({
  getPlatformReleaseNote: mocks.get,
  savePlatformReleaseNote: mocks.save,
}));
vi.mock("@/controllers/request", () => ({ showApiError: mocks.error }));
vi.mock("@bisheng/ui", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@bisheng/ui")>()),
  toast: { show: mocks.toast },
}));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

const note = {
  revision: 2,
  version: "3.1.0",
  title: "更新说明",
  content: "第一行",
  published: false,
  published_at: null,
  current_version: "3.1.0",
};

function renderSettings() {
  const context = { reloadConfig: mocks.reload } as any;
  return render(
    <locationContext.Provider value={context}>
      <PlatformReleaseSettings />
    </locationContext.Provider>,
  );
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

it("edits and publishes a release note", async () => {
  mocks.get.mockResolvedValue(note);
  mocks.save.mockResolvedValue({
    ...note,
    revision: 3,
    content: "第一行\n第二行",
    published: true,
    published_at: "2026-12-24T08:00:00+00:00",
  });
  renderSettings();
  const content = await screen.findByLabelText("releaseNote.content");
  fireEvent.change(content, { target: { value: "第一行\n第二行" } });
  fireEvent.click(screen.getByRole("switch", { name: "releaseNote.publishNotice" }));
  fireEvent.click(screen.getByRole("button", { name: "releaseNote.saveAndPublish" }));
  await waitFor(() =>
    expect(mocks.save).toHaveBeenCalledWith({
      version: "3.1.0",
      title: "更新说明",
      content: "第一行\n第二行",
      published: true,
    }),
  );
  expect(mocks.reload).toHaveBeenCalledTimes(1);
  expect(mocks.toast).toHaveBeenCalledWith({ type: "success", message: "releaseNote.saved" });
});

it("requires content before publishing and reports failed loads", async () => {
  mocks.get.mockResolvedValue(note);
  renderSettings();
  const content = await screen.findByLabelText("releaseNote.content");
  fireEvent.change(content, { target: { value: "" } });
  fireEvent.click(screen.getByRole("switch", { name: "releaseNote.publishNotice" }));
  fireEvent.click(screen.getByRole("button", { name: "releaseNote.saveAndPublish" }));
  expect(mocks.save).not.toHaveBeenCalled();
  expect(mocks.toast).toHaveBeenCalledWith({ type: "error", message: "releaseNote.contentRequired" });

  cleanup();
  mocks.get.mockRejectedValueOnce(new Error("offline"));
  renderSettings();
  expect(await screen.findByRole("alert")).toHaveTextContent("releaseNote.unavailable");
  fireEvent.click(screen.getByRole("button", { name: "releaseNote.retry" }));
  await waitFor(() => expect(mocks.get).toHaveBeenCalledTimes(3));
});

it("keeps a saved published note loaded after saving a draft state", async () => {
  const published = { ...note, published: true, published_at: "2026-12-24T08:00:00+00:00", revision: 4 };
  mocks.get.mockResolvedValue(published);
  mocks.save.mockResolvedValue({ ...published, published: false, revision: 4 });
  renderSettings();
  await screen.findByDisplayValue("更新说明");
  fireEvent.click(screen.getByRole("switch", { name: "releaseNote.publishNotice" }));
  fireEvent.click(screen.getByRole("button", { name: "releaseNote.saveDraft" }));
  await waitFor(() => expect(mocks.save).toHaveBeenCalledWith(expect.objectContaining({ published: false })));
  expect(await screen.findByText("releaseNote.draftHint")).toBeTruthy();
});
