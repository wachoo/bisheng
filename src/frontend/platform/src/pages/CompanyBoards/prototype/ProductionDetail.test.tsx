import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { createInstance } from "i18next";
import type { ReactNode } from "react";
import { I18nextProvider } from "react-i18next";
import { MemoryRouter } from "react-router-dom";
import { beforeAll, expect, it, vi } from "vitest";
import { getActivityTrends, type TrendPeriod, type TrendRow } from "@/controllers/API/activityTrends";
import { getDeliverables, type DeliveryPage } from "@/controllers/API/companyProduction";
import activityCharts from "../../../../public/locales/en-US/activityCharts.json";
import companyBoards from "../../../../public/locales/en-US/companyBoards.json";
import Impact from "./Impact";
import { ProductionDetail } from "./ProductionDetail";
import type { PrototypeViewProps } from "./types";

vi.unmock("react-i18next");
vi.mock("@/contexts/userContext", async () => {
  const { createContext } = await import("react");
  return { userContext: createContext({ user: null }) };
});
vi.mock("@/controllers/API/companyProduction", () => ({ getDeliverables: vi.fn() }));
vi.mock("@/controllers/API/activityTrends", () => ({ getActivityTrends: vi.fn(), getRangeTrends: vi.fn(async () => ({buckets: [], undated_deliverables: 0})) }));
vi.mock("./EmployeeUsageCloud", () => ({ EmployeeUsageCloud: () => null }));

const i18n = createInstance();
beforeAll(async () => {
  await i18n.init({ lng: "en-US", defaultNS: "activityCharts", resources: { "en-US": { activityCharts, companyBoards } } });
});

function renderBoard(component: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <I18nextProvider i18n={i18n}>
        <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
          {component}
        </MemoryRouter>
      </I18nextProvider>
    </QueryClientProvider>,
  );
}

it("shows each counted delivery type and keeps an unknown type separate from other files", async () => {
  vi.mocked(getDeliverables).mockResolvedValue({
    deliverables: 16, files_known: false, total: 16, data: [],
    categories: [
      { category: "word", count: 2 },
      { category: "spreadsheet", count: 3 },
      { category: "presentation", count: 4 },
      { category: "pdf", count: 1 },
      { category: "archive", count: 2 },
      { category: "other", count: 3 },
      { category: null, count: 1 },
    ],
  });
  renderBoard(<ProductionDetail target="deliveries:all" range={{ kind: "all" }} open={vi.fn()} />);
  expect(await screen.findByRole("row", { name: "Word 2" })).toBeInTheDocument();
  expect(screen.getByRole("row", { name: "Spreadsheets 3" })).toBeInTheDocument();
  expect(screen.getByRole("row", { name: "Presentations 4" })).toBeInTheDocument();
  expect(screen.getByRole("row", { name: "PDF 1" })).toBeInTheDocument();
  expect(screen.getByRole("row", { name: "Archives 2" })).toBeInTheDocument();
  expect(screen.getByRole("row", { name: "Other 3" })).toBeInTheDocument();
  expect(screen.getByRole("row", { name: "Unknown type 1" })).toBeInTheDocument();
  expect(screen.getByText("Some historical deliverables could not be verified. Confirmed records are shown.")).toBeInTheDocument();
});

it("shows a delivery's Beijing time, source, and form while leaving unknown historical fields explicit", async () => {
  const data: DeliveryPage["data"] = [
    { occurred_at: "2026-11-18T16:07:09Z", employee_name: "A", kind: "file", category: "word", source: "assistant" },
    { occurred_at: "2026-11-18T15:59:59Z", employee_name: "B", kind: "file", category: "spreadsheet", format: "xlsx", source: "workflow" },
    { occurred_at: "2026-11-18T15:00:00Z", employee_name: null, kind: "version", category: "page", source: "workbench" },
    { occurred_at: null, employee_name: "C", kind: "file", category: null, source: null },
  ];
  vi.mocked(getDeliverables).mockResolvedValue({
    deliverables: 4, files_known: true, categories: [], total: 4, data,
  });
  renderBoard(<ProductionDetail target="deliveries:all" range={{ kind: "all" }} open={vi.fn()} />);

  expect(await screen.findByRole("columnheader", { name: "Output time (Beijing time)" })).toBeInTheDocument();
  expect(screen.getByRole("columnheader", { name: "Source" })).toBeInTheDocument();
  const records = screen.getByRole("columnheader", { name: "Delivery form" }).closest("table")!;
  expect(within(records).getByRole("row", {
    name: "11/19/2026, 00:07:09 A App File Word",
  })).toBeInTheDocument();
  expect(within(records).getByRole("row", { name: /B Workflow File Spreadsheets · XLSX/ })).toBeInTheDocument();
  expect(within(records).getByRole("row", { name: /Workspace Project version Web pages/ })).toBeInTheDocument();
  expect(within(records).getByRole("row", { name: "Unknown C Unknown File Unknown type" })).toBeInTheDocument();
});

it("includes new file types and unknown historical types in the annual delivery summary", async () => {
  function delivery(category: TrendRow["output_category"], successful: number): TrendRow {
    return {
      kind: "file", asset_id: null, department_id: null, successful,
      failed: 0, cancelled: 0, entered: 0, timed: 0, active_seconds: 0, linked: 0,
      negative: 0, eligible_replies: 0, rated_positive: 0, rated_negative: 0, tokens: null,
      rounds: 0, output_category: category,
    };
  }
  const period: TrendPeriod = {
    month: 1,
    files_known: false,
    rows: [delivery("word", 3), delivery("word", 2), delivery(null, 4), delivery("spreadsheet", 3), delivery("document", 1)],
  };
  vi.mocked(getActivityTrends).mockResolvedValue({ months: [period], year: period, last90: period });
  const props: PrototypeViewProps = {
    board: "lead", period: "2026-01", registers: [], changePeriod: vi.fn(), open: vi.fn(),
    access: { lead: true, monitor: false, manage: false, resolve: false },
    data: {
      year: 2026, month: 1, cutoff: "2026-01-31", catalog_as_of: "2026-01-31",
      ledger: [], assets: [], departments: [],
      strategy: { employee_built: 0, scene_launched: 0, knowledge_verified: 0, employee_target: null, scene_target: null, knowledge_planned: 0, knowledge_categories: [] },
      satisfaction: { successful: 0, linked: 0, negative: 0, positive_rate: null },
      runtime: {
        scope: "annual", observed_runs: 0, successful_tasks: null, failed_tasks: null, active_seconds: null,
        timed_tasks: 0, timing_coverage: 0, tool_success: null, tool_failure: null, skill_calls: null,
        knowledge_success: null, file_outputs: null, code_versions: null, deliverables: null, coverage_note: "",
        recent_runs: [], usage: [], department_usage: [], detail_access: false, observed_timing_coverage: 0,
      },
    },
  };
  renderBoard(<Impact {...props} />);

  const summary = await screen.findByRole("button", { name: /Annual deliverables.*Word 5/ });
  expect(summary).toHaveTextContent("Confirmed");
  expect(summary).toHaveTextContent("Word 5 · Unknown type 4 · Spreadsheets 3");
});
