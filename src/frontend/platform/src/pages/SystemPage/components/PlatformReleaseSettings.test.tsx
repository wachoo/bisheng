import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import type { ContextType } from "react";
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

interface MockSelectOption {
  value: string;
  label: string;
}

interface MockSelectProps {
  options: MockSelectOption[];
  value?: string | null;
  onChange?: (value: string | null, option?: MockSelectOption) => void;
  placeholder?: string;
  "aria-label"?: string;
}

vi.mock("@/controllers/API/platformReleaseNote", () => ({
  getPlatformReleaseNote: mocks.get,
  savePlatformReleaseNote: mocks.save,
}));
vi.mock("@/controllers/request", () => ({ showApiError: mocks.error }));
vi.mock("@bisheng/ui", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@bisheng/ui")>()),
  toast: { show: mocks.toast },
  Select: ({ options, value, onChange, placeholder, ...props }: MockSelectProps) => (
    <select
      aria-label={props["aria-label"]}
      value={value ?? ""}
      onChange={(event) => {
        const next = event.target.value || null;
        onChange?.(next, options.find((option) => option.value === next));
      }}
    >
      <option value="">{placeholder}</option>
      {options.map((option) => (
        <option key={option.value} value={option.value}>
          {option.label}
        </option>
      ))}
    </select>
  ),
}));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

const oldNote = {
  version: "3.1.2",
  title: "Old note",
  content: "Old content",
  updated_at: "2026-12-23T08:00:00+00:00",
  active: true,
  pending: false,
};

const newNote = {
  version: "3.1.3",
  title: "New note",
  content: "New content",
  updated_at: "2026-12-24T08:00:00+00:00",
  active: false,
  pending: false,
};

const details = {
  revision: 2,
  active_version: "3.1.2",
  published_at: "2026-12-23T08:00:00+00:00",
  current_version: "3.1.3",
  notes: [newNote, oldNote],
};

function renderSettings() {
  const context = { reloadConfig: mocks.reload } as unknown as ContextType<typeof locationContext>;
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

it("loads the active version and publishes the selected version", async () => {
  mocks.get.mockResolvedValue(details);
  mocks.save.mockResolvedValue({
    ...details,
    revision: 3,
    published_at: "2026-12-24T09:00:00+00:00",
    notes: [{ ...oldNote, content: "Published content", pending: false }, newNote],
  });
  renderSettings();
  expect(await screen.findByLabelText("releaseNote.content")).toHaveValue("Old content");
  expect(screen.getByText("releaseNote.activeVersion")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("releaseNote.content"), { target: { value: "Published content" } });
  fireEvent.click(screen.getByRole("button", { name: "releaseNote.saveAndPublish" }));
  await waitFor(() =>
    expect(mocks.save).toHaveBeenCalledWith({
      version: "3.1.2",
      title: "Old note",
      content: "Published content",
      published: true,
    }),
  );
  expect(mocks.reload).toHaveBeenCalledTimes(1);
  expect(mocks.toast).toHaveBeenCalledWith({ type: "success", message: "releaseNote.published" });
});

it("selects a historical version and saves it as a draft", async () => {
  mocks.get.mockResolvedValue(details);
  mocks.save.mockResolvedValue({
    ...details,
    revision: 2,
    notes: [{ ...newNote, title: "New note 2", pending: false }, oldNote],
  });
  renderSettings();
  await screen.findByLabelText("releaseNote.content");
  fireEvent.change(screen.getByLabelText("releaseNote.selectVersion"), { target: { value: "3.1.3" } });
  expect(screen.getByLabelText("releaseNote.titleField")).toHaveValue("New note");
  fireEvent.change(screen.getByLabelText("releaseNote.titleField"), { target: { value: "New note 2" } });
  fireEvent.click(screen.getByRole("button", { name: "releaseNote.saveDraft" }));
  await waitFor(() =>
    expect(mocks.save).toHaveBeenCalledWith({
      version: "3.1.3",
      title: "New note 2",
      content: "New content",
      published: false,
    }),
  );
  expect(mocks.toast).toHaveBeenCalledWith({ type: "success", message: "releaseNote.saved" });
});

it("creates a new version and requires content before publishing", async () => {
  mocks.get.mockResolvedValue({ ...details, active_version: null, published_at: null, notes: [newNote] });
  renderSettings();
  await screen.findByLabelText("releaseNote.content");
  fireEvent.click(screen.getByRole("button", { name: "releaseNote.newVersion" }));
  const version = screen.getByLabelText("releaseNote.version");
  expect(version).toHaveValue("3.1.3");
  expect(version).not.toHaveAttribute("readonly");
  fireEvent.click(screen.getByRole("button", { name: "releaseNote.saveAndPublish" }));
  expect(mocks.save).not.toHaveBeenCalled();
  expect(mocks.toast).toHaveBeenCalledWith({ type: "error", message: "releaseNote.contentRequired" });
});

it("shows pending changes and reports failed loads", async () => {
  mocks.get.mockResolvedValue({ ...details, notes: [{ ...oldNote, pending: true }, newNote] });
  renderSettings();
  expect(await screen.findByText("releaseNote.pendingHint")).toBeTruthy();

  cleanup();
  mocks.get.mockRejectedValueOnce(new Error("offline"));
  renderSettings();
  expect(await screen.findByRole("alert")).toHaveTextContent("releaseNote.unavailable");
  fireEvent.click(screen.getByRole("button", { name: "releaseNote.retry" }));
  await waitFor(() => expect(mocks.get).toHaveBeenCalledTimes(3));
});
