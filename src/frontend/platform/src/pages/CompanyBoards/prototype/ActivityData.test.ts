import { expect, it, vi } from "vitest";
import type { TrendPeriod, TrendRow } from "@/controllers/API/activityTrends";
import { aggregation } from "./ActivityData";

vi.mock("@/contexts/userContext", () => ({ userContext: {} }));
vi.mock("@/controllers/API/companyMonitoring", () => ({}));
vi.mock("@/controllers/API/activityTrends", () => ({}));

it("keeps historical Skill uses in observed totals without marking other departments as measured", () => {
  const employee: TrendRow = {
    kind: "employee", asset_id: "assistant:1", department_id: 10, successful: 3, failed: 0,
    cancelled: 0, entered: 0, timed: 0, active_seconds: 0, linked: 0, negative: 0,
    tokens: null, rounds: 0, output_category: null, eligible_replies: 0, rated_positive: 0, rated_negative: 0,
  };
  const skill: TrendRow = { ...employee, kind: "skill", asset_id: "skill:42", department_id: 20, successful: 0, entered: 2 };
  const period: TrendPeriod = { month: 1, rows: [employee, skill], files_known: true };
  expect(aggregation(period).uses()).toBe(5);
  expect(aggregation(period).uses("skill")).toBe(2);
  expect(aggregation(period, undefined, "10").uses()).toBe(3);
  expect(aggregation(period, undefined, "10").uses("skill")).toBeNull();
  expect(aggregation(period, "skill:43").uses("skill")).toBeNull();
});

it("includes default positives in eligible replies and counts each employee reply once in company totals", () => {
  const employee: TrendRow = {
    kind: "employee", asset_id: "assistant:1", department_id: 10, successful: 4, failed: 0,
    cancelled: 0, entered: 0, timed: 0, active_seconds: 0, linked: 4, negative: 1,
    tokens: null, rounds: 4, output_category: null, eligible_replies: 4, rated_positive: 1, rated_negative: 1,
  };
  const tool: TrendRow = {
    ...employee, kind: "tool", asset_id: "tool:42", successful: 5, eligible_replies: 2, rated_positive: 0, rated_negative: 0,
  };
  const period: TrendPeriod = { month: 1, rows: [employee, tool], files_known: true };
  expect(aggregation(period)).toMatchObject({
    rating: 0.75, ratings: 4, explicitPositive: 1, defaultPositive: 2, negativeRatings: 1,
  });
  expect(aggregation(period, "tool:42")).toMatchObject({ rating: 1, ratings: 2, defaultPositive: 2 });
  expect(aggregation(period, "tool:43").rating).toBeNull();
});

it("includes confirmed versions when historic file counts are incomplete", () => {
  const version: TrendRow = {
    kind: "version", asset_id: "flow:1", department_id: null, successful: 1, failed: 0,
    cancelled: 0, entered: 0, timed: 0, active_seconds: 0, linked: 0, negative: 0,
    tokens: null, rounds: 0, output_category: "page", eligible_replies: 0, rated_positive: 0, rated_negative: 0,
  };
  const period: TrendPeriod = { month: 1, rows: [version], files_known: false };
  expect(aggregation(period)).toMatchObject({ files: null, versions: 1, deliveries: 1, deliveriesPartial: true });
});
