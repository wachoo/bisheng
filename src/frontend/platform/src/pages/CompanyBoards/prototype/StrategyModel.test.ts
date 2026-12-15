import { expect, it } from "vitest";
import type { BoardOverview } from "@/controllers/API/companyBoards";
import { strategyRows } from "./StrategyModel";

it("limits the construction ledger to online employees with a first release", () => {
  const release = (asset_key: string, effective_date = "2026-12-03") => ({
    kind: "release", asset_key, effective_date,
  });
  const data = {
    year: 2026,
    cutoff: "2026-12-10",
    assets: [
      { id: "flow:online", kind: "employee" },
      { id: "app:dify", kind: "employee" },
      { id: "assistant:never-released", kind: "employee" },
      { id: "assistant:last-year", kind: "employee" },
    ],
    ledger: [
      release("flow:online"), release("app:dify"),
      release("flow:offline"), release("assistant:deleted"),
      release("assistant:last-year", "2025-12-01"),
    ],
    departments: [],
    runtime: { usage: [] },
  } as unknown as BoardOverview;

  const { workers, onlineWorkers, employeeBuiltMonths } = strategyRows(data);
  expect(employeeBuiltMonths[11]).toBe(2);
  expect(onlineWorkers.map((row) => row.asset_key)).toEqual(["flow:online", "app:dify"]);
  expect(workers.map((row) => row.asset_key)).toContain("assistant:deleted");
});

it("uses monthly counts from the construction ledger instead of all historical releases", () => {
  const data = {
    year: 2026, month: 12, cutoff: "2026-12-15",
    assets: [], departments: [], ledger: [], runtime: { usage: [] },
    strategy: { employee_built_months: { "2026-11": 9, "2026-12": 15 } },
  } as unknown as BoardOverview;
  expect(strategyRows(data).employeeBuiltMonths).toEqual([...Array(10).fill(0), 9, 15]);
});
