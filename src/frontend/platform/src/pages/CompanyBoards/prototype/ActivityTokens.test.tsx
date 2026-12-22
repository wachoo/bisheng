import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { createInstance } from "i18next";
import { I18nextProvider } from "react-i18next";
import { MemoryRouter } from "react-router-dom";
import { beforeAll, expect, it, vi } from "vitest";
import { getActivityTrends, getRangeTrends, type TrendPeriod, type TrendRow } from "@/controllers/API/activityTrends";
import { getBoardOverview } from "@/controllers/API/companyBoards";
import en from "../../../../public/locales/en-US/activityCharts.json";
import ja from "../../../../public/locales/ja/activityCharts.json";
import zh from "../../../../public/locales/zh-Hans/activityCharts.json";
import Activity, { ActivityDetail } from "./Activity";
import { tokenDisplay } from "./ActivityData";
import { SubjectDetail } from "./SubjectDetail";
import type { PrototypeDetailProps } from "./types";

vi.unmock("react-i18next");
vi.mock("@/contexts/userContext", async () => {
  const { createContext } = await import("react");
  return { userContext: createContext({ user: null }) };
});
vi.mock("@/controllers/API/activityTrends", () => ({ getActivityTrends: vi.fn(), getRangeTrends: vi.fn() }));
vi.mock("@/controllers/API/companyBoards", () => ({ getBoardOverview: vi.fn() }));
vi.mock("./ActivityRanking", () => ({ ActivityRanking: () => null }));

const i18n = createInstance();
const props: PrototypeDetailProps = {
  board: "lead", target: "tokens", title: "Tokens", period: "2026-02", range: "month:2026-02",
  registers: [], changePeriod: vi.fn(), open: vi.fn(),
  access: { lead: true, monitor: false, manage: false, resolve: false },
  data: {
    year: 2026, month: 2, cutoff: "2026-02-28", catalog_as_of: "2026-02-28",
    ledger: [], assets: [], departments: [{ id: 1, name: "Sales" }, { id: 2, name: "Support" }],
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

function period(month: number, ...tokens: number[]): TrendPeriod {
  return { month, files_known: true, rows: tokens.map((value, i): TrendRow => ({
    kind: "model", asset_id: null, department_id: i + 1, successful: 0,
    failed: 0, cancelled: 0, entered: 0, timed: 0, active_seconds: 0, linked: 0,
    negative: 0, eligible_replies: 0, rated_positive: 0, rated_negative: 0, tokens: value,
    rounds: 0, output_category: null,
  })) };
}

function show(component: React.ReactNode) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <I18nextProvider i18n={i18n}>
      <MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>{component}</MemoryRouter>
    </I18nextProvider>
  </QueryClientProvider>);
}

beforeAll(async () => {
  await i18n.init({ lng: "zh-Hans", resources: {
    "zh-Hans": { activityCharts: zh }, "en-US": { activityCharts: en }, ja: { activityCharts: ja },
  } });
  vi.mocked(getBoardOverview).mockResolvedValue(props.data);
});

it("uses the current month unit for the comparison, trend and ranked departments, keeping exact counts", async () => {
  const total = period(2, 13_888_620_000, 9_631_380_000);
  vi.mocked(getActivityTrends).mockResolvedValue({ months: [period(1, 2_000_000), total], year: total, last90: total });
  const { container } = show(<Activity {...props} />);
  const card = await screen.findByTitle("23,520,000,000 Token");
  const unit = i18n.t("activityCharts:tokenHundredMillion");
  expect(card).toHaveTextContent("235.2" + unit);
  expect(screen.getByTitle("2,000,000 Token")).toHaveTextContent("0.02 " + unit);
  fireEvent.click(container.querySelector('[data-chart="tokens"]')!);
  fireEvent.click(container.querySelector('[data-dept-chart="tokens"]')!);
  expect(container.querySelector(".al-chart-topline")).toHaveTextContent(unit);
  expect(container.querySelector(".al-chart-legend")).toHaveTextContent(unit);
  expect(container.querySelector("rect title")).toHaveTextContent("0.02 " + unit + " · 2,000,000 Token");
  expect(screen.getByTitle("13,888,620,000 Token")).toHaveTextContent("138.89");
});

it("scales detail buckets and individual departments by the full selected period", async () => {
  const total = period(2, 199_999_999, 1);
  vi.mocked(getRangeTrends).mockResolvedValue({
    total, buckets: [{ ...total, key: "Feb", start_date: "2026-02-01" }], undated_deliverables: 0,
  });
  show(<><ActivityDetail {...props} /><ActivityDetail {...props} target="departments" />
    <SubjectDetail {...props} target="department:2" /></>);
  expect(await screen.findByTitle("200,000,000 Token")).toHaveTextContent("2");
  expect(screen.getAllByRole("columnheader", { name: zh.tokenHeadingHundredMillion })).toHaveLength(2);
  const row = screen.getByRole("row", { name: /Support/ });
  expect(within(row).getByTitle("1 Token")).toHaveTextContent("0.00000001");
  expect(screen.getAllByTitle("1 Token")).toHaveLength(2);
});

it.each(["zh-Hans", "en-US", "ja"])("preserves zero, unknown and tiny values at both thresholds in %s", lng => {
  const text = i18n.getFixedT(lng, "activityCharts");
  const raw = tokenDisplay(999_999, text);
  expect(raw.format(null)).toBe("—");
  expect(raw.format(0)).toBe("0");
  expect(raw.format(999_999)).toBe("999,999");
  expect(tokenDisplay(1e6, text).format(1)).toBe("0.000001");
  expect(tokenDisplay(1e8, text).format(1)).toBe("0.00000001");
  expect(tokenDisplay(1e8, text).unit).toBe(text("tokenHundredMillion"));
  expect(tokenDisplay(1e8, text).exact(1)).toBe("1 " + text("tokenUnit"));
});
