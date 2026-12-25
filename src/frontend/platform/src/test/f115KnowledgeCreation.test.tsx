import { ApiError } from "@bisheng/api-client";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, afterEach, expect, it, vi } from "vitest";
import { userContext } from "@/contexts/userContext";
import { KnowledgeLibraryDialog } from "@/pages/KnowledgePage/components/KnowledgeLibraryDialog";
import { QaLibraryDialog } from "@/pages/KnowledgePage/components/QaLibraryDialog";
import KnowledgeQa from "@/pages/KnowledgePage/KnowledgeQa";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { knowledgeSpaceApi } from "@/controllers/API/knowledgeSpace";
import { showApiError } from "@/controllers/request";
import { useState } from "react";

const mock = vi.hoisted(() => ({
  create: vi.fn(),
  config: vi.fn(),
  navigate: vi.fn(),
  models: vi.fn(),
  bootstrap: vi.fn(),
  space: vi.fn(),
  update: vi.fn(),
  updateSpace: vi.fn(),
  request: { get: vi.fn(), put: vi.fn() },
}));
vi.mock("react-i18next", () => {
  const t = (key: string) => key;
  return { useTranslation: () => ({ t, i18n: { loadNamespaces: vi.fn(), resolvedLanguage: "en" } }) };
});
vi.mock("@/contexts/userContext", async () => ({
  userContext: (await import("react")).createContext({ user: {} }),
}));
vi.mock("@/controllers/API", () => ({
  createFileLib: mock.create,
  updateKnowledge: mock.update,
  readFileLibDatabase: vi.fn(),
  copyLibDatabase: vi.fn(),
  copyQaDatabase: vi.fn(),
  deleteFileLib: vi.fn(),
}));
vi.mock("@/controllers/API/knowledgeSpace", async (importOriginal) => {
  const actual =
    await importOriginal<typeof import("@/controllers/API/knowledgeSpace")>();
  return {
    ...actual,
    knowledgeSpaceApi: {
      ...actual.knowledgeSpaceApi,
      listVisibleSpaces: vi.fn().mockResolvedValue({
        data: [],
        page_size: 20,
        has_more: false,
        next_cursor: null,
      }),
    },
  };
});
vi.mock("@/util/hook", () => ({
  useInfiniteCursorTable: () => ({
    data: [],
    loading: false,
    hasMore: false,
    search: vi.fn(),
    reload: vi.fn(),
    loadMore: vi.fn(),
  }),
}));
vi.mock("@/components/bs-comp/permission/useResourceActions", () => ({
  useLazyResourceActions: () => ({
    actions: {},
    loading: false,
    load: vi.fn(),
  }),
}));
vi.mock("@/components/bs-comp/permission/PermissionDialog", () => ({
  PermissionDialog: () => null,
}));
vi.mock("@/controllers/API/finetune", () => ({
  getKnowledgeModelConfig: mock.config,
  getModelListApi: mock.models,
}));
vi.mock("@/controllers/request", () => ({
  default: mock.request,
  showApiError: vi.fn(),
}));
vi.mock("react-router-dom", () => ({ useNavigate: () => mock.navigate }));
vi.mock("@/pages/ModelPage/manage", () => ({
  useModel: () => ({ embeddings: [], isLoading: false }),
}));
vi.mock("@/pages/ModelPage/manage/tabs/WorkbenchModel", () => ({
  ModelSelect: () => null,
}));
vi.mock("@/pages/KnowledgePage/components/FileUploadSplitStrategy", () => ({
  default: () => null,
}));
vi.mock("@/pages/KnowledgePage/components/KnowledgeTooltip", () => ({
  KnowledgeHint: () => null,
  KnowledgeTooltip: ({ children }: { children: React.ReactNode }) => children,
}));
const clients: QueryClient[] = [];
function Wrapper({ children }: { children: React.ReactNode }) {
  const [client] = useState(() => {
    const next = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    clients.push(next);
    return next;
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
const scope = {
  identityKey: "user:1",
  tenantId: 60,
  managementTenantId: 60,
  view: "ordinary" as const,
};
const api = {
  ...knowledgeSpaceApi,
  getCreationSettings: mock.bootstrap,
  createSpace: mock.space,
  getSpaceInfo: vi.fn().mockResolvedValue({ id: 23, name: "Library", is_released: false }),
  updateSpaceBasicInfo: mock.updateSpace,
};
afterEach(() => {
  cleanup();
  clients.splice(0).forEach((client) => client.clear());
});
beforeEach(() => {
  vi.clearAllMocks();
  mock.update.mockReset();
  mock.request.get.mockReset().mockResolvedValue({
    year: 2026,
    default_topic: null,
    topic: null,
    revision: 4,
    topics: [{ id: "procurement", name: "Procurement" }],
    categories: [{ id: "policies", name: "Purchasing policies" }],
    knowledge_category_id: null,
  });
  mock.request.put.mockReset().mockResolvedValue({ revision: 5 });
  mock.config.mockResolvedValue({ embedding_model_id: 1 });
  mock.create.mockResolvedValue({ id: 1 });
  mock.space.mockResolvedValue({ id: 1, name: "Test space" });
  mock.models.mockResolvedValue([
    {
      id: 1,
      name: "Provider",
      models: [
        {
          id: 1,
          model_name: "Embedding",
          model_type: "embedding",
          online: true,
        },
      ],
    },
  ]);
  mock.bootstrap.mockResolvedValue({
    embedding_model: { id: "1", name: "Embedding" },
    system_defaults: {
      schema_version: 1,
      document: {
        split_mode: "auto",
        separator: [""],
        separator_rule: ["after"],
        chunk_size: 300,
        chunk_overlap: 20,
        hierarchy_level: 3,
        append_title: false,
        max_chunk_size: 600,
        retain_images: 1,
        force_ocr: 1,
        enable_formula: 0,
        filter_page_header_footer: 0,
      },
      table: {
        slice_length: 10,
        header_start_row: 1,
        header_end_row: 1,
        append_header: 0,
      },
    },
  });
});

it.each([KnowledgeQa])(
  "exposes creation to a tenant admin without a create menu",
  (Page) => {
    const page = <Page />;
    const view = render(
      <userContext.Provider
        value={
          {
            user: { role: "user", is_child_admin: true, web_menu: [] },
          } as never
        }
      >
        {page}
      </userContext.Provider>,
      { wrapper: Wrapper },
    );
    expect(screen.getByRole("button", { name: "create" })).toBeVisible();
    view.rerender(
      <userContext.Provider
        value={
          {
            user: { role: "user", is_child_admin: false, web_menu: [] },
          } as never
        }
      >
        {page}
      </userContext.Provider>,
    );
    expect(screen.queryByRole("button", { name: "create" })).toBeNull();
  },
);

it("fixes expected tenant when opening the unchanged QA form", async () => {
  const Dialog = QaLibraryDialog;
  const props = {
    datalist: [],
    open: true,
    onOpenChange: vi.fn(),
    onLoadEnd: vi.fn(),
  };
  const view = render(
    <userContext.Provider value={{ user: { leaf_tenant_id: 60 } } as never}>
      <Dialog {...props} />
    </userContext.Provider>,
  );
  await waitFor(() => expect(mock.config).toHaveBeenCalled());
  view.rerender(
    <userContext.Provider value={{ user: { leaf_tenant_id: 61 } } as never}>
      <Dialog {...props} />
    </userContext.Provider>,
  );
  fireEvent.change(screen.getByPlaceholderText("lib.enterLibraryName"), {
    target: { value: "Test library" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: /^(finishCreate|completeCreation)$/ }),
  );
  await waitFor(() =>
    expect(mock.create).toHaveBeenCalledWith(
      expect.objectContaining({ expected_tenant_id: 60 }),
    ),
  );
});

it("blocks QA submission when current membership is unknown", async () => {
  const Dialog = QaLibraryDialog;
  render(
    <userContext.Provider value={{ user: {} } as never}>
      <Dialog datalist={[]} open onOpenChange={vi.fn()} onLoadEnd={vi.fn()} />
    </userContext.Provider>,
  );
  await waitFor(() => expect(mock.config).toHaveBeenCalled());
  fireEvent.change(screen.getByPlaceholderText("lib.enterLibraryName"), {
    target: { value: "Test library" },
  });
  fireEvent.click(
    screen.getByRole("button", { name: /^(finishCreate|completeCreation)$/ }),
  );
  expect(mock.create).not.toHaveBeenCalled();
});

it("pins SPACE creation to its opening scope instead of rereading a changed leaf", async () => {
  const props = {
    datalist: [],
    scope,
    api,
    open: true,
    onOpenChange: vi.fn(),
    onLoadEnd: vi.fn(),
  };
  const view = render(
    <userContext.Provider value={{ user: { leaf_tenant_id: 60 } } as never}>
      <KnowledgeLibraryDialog {...props} />
    </userContext.Provider>,
    { wrapper: Wrapper },
  );
  await screen.findByRole("radio", { name: /autoSplit/ });
  view.rerender(
    <userContext.Provider value={{ user: { leaf_tenant_id: 61 } } as never}>
      <KnowledgeLibraryDialog {...props} />
    </userContext.Provider>,
  );
  fireEvent.change(screen.getByRole("textbox", { name: "f118.space_name" }), {
    target: { value: "Test space" },
  });
  fireEvent.click(screen.getByRole("button", { name: "finishCreate" }));
  await waitFor(() =>
    expect(mock.space).toHaveBeenCalledWith(
      expect.objectContaining({
        name: "Test space",
        embedding_model_id: 1,
        processing_defaults: expect.any(Object),
      }),
      60,
    ),
  );
  expect(mock.create).not.toHaveBeenCalled();
});

it("blocks SPACE creation before any read when its execution tenant is unknown", async () => {
  render(
    <KnowledgeLibraryDialog
      datalist={[]}
      scope={{ ...scope, tenantId: 0, managementTenantId: null }}
      api={api}
      open
      onOpenChange={vi.fn()}
      onLoadEnd={vi.fn()}
    />,
    { wrapper: Wrapper },
  );
  await screen.findByText("f118.scope_unavailable");
  expect(mock.bootstrap).not.toHaveBeenCalled();
  expect(mock.space).not.toHaveBeenCalled();
});

type LibraryKind = "space" | "qa";

function renderLibraryForm(kind: LibraryKind, options: {
  editing?: boolean;
  systemAdmin?: boolean;
  onOpenChange?: () => void;
  onLoadEnd?: () => void;
} = {}) {
  const props = {
    datalist: [],
    open: true,
    mode: options.editing ? "edit" as const : "create" as const,
    currentLib: options.editing ? { id: 23, name: "Library", model: 99 } : null,
    onOpenChange: options.onOpenChange ?? vi.fn(),
    onLoadEnd: options.onLoadEnd ?? vi.fn(),
  };
  return render(
    <userContext.Provider value={{ user: { leaf_tenant_id: 60, is_global_super: options.systemAdmin } } as never}>
      {kind === "space"
        ? <KnowledgeLibraryDialog {...props} scope={scope} api={api} />
        : <QaLibraryDialog {...props} />}
    </userContext.Provider>,
    { wrapper: Wrapper },
  );
}

function libraryNameInput(kind: LibraryKind) {
  return kind === "space"
    ? screen.getByRole("textbox", { name: "f118.space_name" })
    : screen.getByPlaceholderText("lib.enterLibraryName");
}

const libraryCreate = (kind: LibraryKind) => kind === "space" ? mock.space : mock.create;
const libraryUpdate = (kind: LibraryKind) => kind === "space" ? mock.updateSpace : mock.update;
const scopeHeader = { headers: { "X-Management-Tenant": "60" } };

async function submitLibrary(buttonName: string | RegExp) {
  const submit = await screen.findByRole("button", { name: buttonName });
  await waitFor(() => expect(submit).toBeEnabled());
  await act(async () => { fireEvent.click(submit); });
}

it.each((["space", "qa"] as const))("saves a department independently from existing %s settings", async kind => {
  const assignment = "/api/v1/company-boards/asset-departments/knowledge%3A23";
  const getContext = mock.request.get.getMockImplementation()!;
  mock.request.get.mockImplementation((url: string) => url === assignment
    ? Promise.resolve({
        item: { id: "knowledge:23", name: "Library", kind: "knowledge", department_id: null, override_department_id: null, revision: 0 },
        departments: [{ id: 9, name: "Finance", parent_id: null }],
      })
    : getContext(url));
  renderLibraryForm(kind, { editing: true, systemAdmin: true });
  fireEvent.click(await screen.findByRole("button", { name: "assetDepartments.editAsset" }));
  fireEvent.click(await screen.findByRole("button", { name: "Finance" }));
  fireEvent.click(screen.getByRole("button", { name: "assetDepartments.save" }));
  await waitFor(() => expect(mock.request.put).toHaveBeenCalledExactlyOnceWith(
    assignment, { department_id: 9, revision: 0 }, undefined,
  ));
  expect(libraryUpdate(kind)).not.toHaveBeenCalled();
});

it.each((["space", "qa"] as const))('creates the library when both board fields are forbidden', async kind => {
  mock.request.get.mockRejectedValue(new ApiError({ status_code: 403 }, { message: 'Forbidden' }))
  const onOpenChange = vi.fn()
  renderLibraryForm(kind, { onOpenChange });
  await waitFor(() => expect(screen.queryByText('assetContext.loading')).not.toBeInTheDocument())
  expect(mock.request.get).toHaveBeenCalledWith('/api/v1/company-boards/asset-context/options', {
    silent: true, ...(kind === 'space' && scopeHeader),
  })
  expect(screen.queryByRole('combobox', { name: 'assetContext.topic' })).not.toBeInTheDocument()
  expect(screen.queryByRole('combobox', { name: 'assetContext.category' })).not.toBeInTheDocument()
  expect(screen.queryByText('assetContext.loadFailed')).not.toBeInTheDocument()
  fireEvent.change(libraryNameInput(kind), { target: { value: 'Procurement standards' } })
  await submitLibrary(/^(finishCreate|completeCreation)$/)
  await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  expect(libraryCreate(kind)).toHaveBeenCalledOnce()
  expect(mock.request.put).not.toHaveBeenCalled()
})

it.each((["space", "qa"] as const))('shows the server default without requiring a separate write', async kind => {
  mock.request.get.mockResolvedValue({
    year: 2026, default_topic: null, topics: [],
    categories: [{ id: 'other', name: 'Other' }],
    default_knowledge_category_id: 'other',
  })
  const onOpenChange = vi.fn()
  renderLibraryForm(kind, { onOpenChange });
  expect(await screen.findByText('Other')).toBeVisible()
  fireEvent.change(libraryNameInput(kind), { target: { value: 'Procurement standards' } })
  await submitLibrary(/^(finishCreate|completeCreation)$/)
  await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  expect(libraryCreate(kind)).toHaveBeenCalledOnce()
  expect(mock.request.put).not.toHaveBeenCalled()
})

function forbiddenResponse() {
  return new ApiError(null, { message: 'Forbidden', response: { status: 403, data: null } })
}

it('edits library details when the asset context responds with HTTP 403', async () => {
  mock.request.get.mockRejectedValue(forbiddenResponse())
  const onLoadEnd = vi.fn()
  renderLibraryForm("space", { editing: true, onLoadEnd });
  await waitFor(() => expect(screen.queryByText('assetContext.loading')).not.toBeInTheDocument())
  expect(screen.queryByRole('combobox', { name: 'assetContext.topic' })).not.toBeInTheDocument()
  expect(screen.queryByRole('combobox', { name: 'assetContext.category' })).not.toBeInTheDocument()
  fireEvent.change(await screen.findByDisplayValue('Library'), { target: { value: 'Procurement standards' } })
  fireEvent.click(screen.getByRole('button', { name: 'confirm' }))
  await waitFor(() => expect(onLoadEnd).toHaveBeenCalledOnce())
  expect(libraryUpdate("space")).toHaveBeenCalledOnce()
  expect(mock.request.put).not.toHaveBeenCalled()
})

it.each(["finishCreate", "createImport"])("retries only the assignment after %s creates a space", async button => {
  mock.request.put.mockRejectedValueOnce(new ApiError({ status_code: 25022 }, { message: "Invalid resource" }))
  renderLibraryForm("space")
  fireEvent.click(await screen.findByRole("combobox", { name: "assetContext.topic" }))
  fireEvent.click(await screen.findByRole("option", { name: "Procurement" }))
  fireEvent.change(libraryNameInput("space"), { target: { value: "Procurement standards" } })
  await submitLibrary(button)
  expect(await screen.findByText("f118.space_created_assignment_failed")).toBeVisible()
  expect(showApiError).not.toHaveBeenCalled()
  expect(mock.navigate).not.toHaveBeenCalled()
  expect(mock.request.put).toHaveBeenCalledWith("/api/v1/company-boards/asset-context/knowledge%3A1",
    { year: 2026, revision: 4, topic: "procurement" }, { ...scopeHeader, showError: false })
  await submitLibrary("f118.retry_assignment")
  await waitFor(() => expect(mock.navigate).toHaveBeenCalledWith(button === "createImport" ? "/filelib/upload/1" : "/filelib/1"))
  expect(mock.space).toHaveBeenCalledOnce()
  expect(mock.request.put).toHaveBeenCalledTimes(2)
  expect(mock.request.put.mock.calls[1]).toEqual(mock.request.put.mock.calls[0])
})

it("retries the same assignment without assuming a timed out write failed", async () => {
  mock.request.put.mockRejectedValueOnce(new ApiError({ code: "ETIMEDOUT" }, { message: "Timeout" }))
  renderLibraryForm("space")
  fireEvent.click(await screen.findByRole("combobox", { name: "assetContext.category" }))
  fireEvent.click(await screen.findByRole("option", { name: "Purchasing policies" }))
  fireEvent.change(libraryNameInput("space"), { target: { value: "Procurement standards" } })
  await submitLibrary("createImport")
  expect(await screen.findByText("f118.space_assignment_unconfirmed")).toBeVisible()
  expect(libraryNameInput("space")).toBeDisabled()
  expect(screen.getByRole("combobox", { name: "assetContext.category" })).toBeDisabled()
  await submitLibrary("f118.retry_assignment")
  await waitFor(() => expect(mock.navigate).toHaveBeenCalledWith("/filelib/upload/1"))
  expect(mock.space).toHaveBeenCalledOnce()
  expect(mock.request.put.mock.calls[1]).toEqual(mock.request.put.mock.calls[0])
})

it('finishes creating a library when the selected classification can no longer be written', async () => {
  mock.request.put.mockRejectedValue(forbiddenResponse())
  const onOpenChange = vi.fn()
  renderLibraryForm("space", { onOpenChange });
  fireEvent.click(await screen.findByRole('combobox', { name: 'assetContext.category' }))
  fireEvent.click(await screen.findByRole('option', { name: 'Purchasing policies' }))
  fireEvent.change(libraryNameInput("space"), { target: { value: 'Procurement standards' } })
  await submitLibrary('finishCreate')
  await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  expect(libraryCreate("space")).toHaveBeenCalledOnce()
  expect(mock.request.put).toHaveBeenCalledOnce()
})

it.each((["space", "qa"] as const))('edits both board fields on an existing library with an unavailable embedding model', async kind => {
  mock.update.mockRejectedValue(new Error('Embedding model is unavailable'))
  const onLoadEnd = vi.fn()
  renderLibraryForm(kind, { editing: true, onLoadEnd });
  await screen.findByDisplayValue('Library')
  const topic = await screen.findByRole('combobox', { name: 'assetContext.topic' })
  expect(topic).toHaveTextContent('assetContext.unassignedTopic')
  fireEvent.click(topic)
  fireEvent.click(await screen.findByRole('option', { name: 'Procurement' }))
  fireEvent.click(screen.getByRole('combobox', { name: 'assetContext.category' }))
  fireEvent.click(await screen.findByRole('option', { name: 'Purchasing policies' }))
  fireEvent.click(screen.getByRole('button', { name: 'confirm' }))
  await waitFor(() => expect(onLoadEnd).toHaveBeenCalledOnce())
  expect(mock.request.get).toHaveBeenCalledWith('/api/v1/company-boards/asset-context/knowledge%3A23', {
    silent: true, ...(kind === 'space' && scopeHeader),
  })
  expect(mock.request.put).toHaveBeenCalledWith('/api/v1/company-boards/asset-context/knowledge%3A23', {
    year: 2026, revision: 4, topic: 'procurement', knowledge_category_id: 'policies',
  }, ...(kind === 'space' ? [scopeHeader] : []))
  expect(libraryUpdate(kind)).not.toHaveBeenCalled()
})

it.each((["space", "qa"] as const))('saves a business category while the library topic is unassigned', async kind => {
  const onLoadEnd = vi.fn()
  renderLibraryForm(kind, { editing: true, onLoadEnd });
  await screen.findByDisplayValue('Library')
  fireEvent.click(await screen.findByRole('combobox', { name: 'assetContext.category' }))
  fireEvent.click(await screen.findByRole('option', { name: 'Purchasing policies' }))
  fireEvent.click(screen.getByRole('button', { name: 'confirm' }))
  await waitFor(() => expect(onLoadEnd).toHaveBeenCalledOnce())
  expect(mock.request.put).toHaveBeenCalledWith('/api/v1/company-boards/asset-context/knowledge%3A23', {
    year: 2026, revision: 4, topic: '', knowledge_category_id: 'policies',
  }, ...(kind === 'space' ? [scopeHeader] : []))
})

it.each((["space", "qa"] as const))('retries only the category after the library details were saved', async kind => {
  mock.request.put.mockRejectedValueOnce(new Error('Temporary failure'))
  const onLoadEnd = vi.fn()
  renderLibraryForm(kind, { editing: true, onLoadEnd });
  fireEvent.change(await screen.findByDisplayValue('Library'), { target: { value: 'New library name' } })
  fireEvent.click(await screen.findByRole('combobox', { name: 'assetContext.category' }))
  fireEvent.click(await screen.findByRole('option', { name: 'Purchasing policies' }))
  const save = screen.getByRole('button', { name: 'confirm' })
  fireEvent.click(save)
  await screen.findByText('assetContext.editFailed')
  expect(onLoadEnd).not.toHaveBeenCalled()
  fireEvent.click(save)
  await waitFor(() => expect(onLoadEnd).toHaveBeenCalledOnce())
  expect(libraryUpdate(kind)).toHaveBeenCalledOnce()
  expect(mock.request.put).toHaveBeenCalledTimes(2)
  expect(mock.request.get).toHaveBeenCalledOnce()
})
