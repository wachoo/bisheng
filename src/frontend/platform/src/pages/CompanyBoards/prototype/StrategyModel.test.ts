import { expect, it } from "vitest";
import type { BoardOverview, LedgerRow } from "@/controllers/API/companyBoards";
import { strategyRows } from "./StrategyModel";

it("limits the construction ledger to online employees with a first release", () => {
  const release = (asset_key: string, effective_date = "2026-12-03"): LedgerRow => ({
    id: asset_key, name: asset_key, kind: "release", asset_key, effective_date,
    year: Number(effective_date.slice(0, 4)), revision: 1, indicator: null,
    target: null, unit: null, department_id: null, parent_id: null,
  });
  const data: BoardOverview = {
    year: 2026,
    month: 12,
    cutoff: "2026-12-10",
    catalog_as_of: "2026-12-10",
    assets: [
      "flow:online", "app:dify", "assistant:never-released", "assistant:last-year",
    ].map((id) => ({ id, name: id, department_id: null, kind: "employee" as const })),
    ledger: [
      release("flow:online"), release("app:dify"),
      release("flow:offline"), release("assistant:deleted"),
      release("assistant:last-year", "2025-12-01"),
    ],
    departments: [],
    runtime: {
      scope: "month", observed_runs: 0, successful_tasks: null, failed_tasks: null,
      active_seconds: null, timed_tasks: 0, timing_coverage: null, tool_success: null, tool_failure: null,
      skill_calls: null, knowledge_success: null, file_outputs: null, code_versions: null,
      deliverables: null, coverage_note: "", recent_runs: [], usage: [], department_usage: [],
      detail_access: false, observed_timing_coverage: null,
    },
    strategy: {
      employee_built: 0, scene_launched: 0, knowledge_verified: 0, employee_target: null,
      scene_target: null, knowledge_planned: 0, knowledge_categories: [],
    },
    satisfaction: { successful: 0, linked: 0, negative: 0, positive_rate: null },
  };

  const { workers, onlineWorkers } = strategyRows(data);
  expect(onlineWorkers.map((row) => row.asset_key)).toEqual(["flow:online", "app:dify"]);
  expect(workers.map((row) => row.asset_key)).toContain("assistant:deleted");
});
