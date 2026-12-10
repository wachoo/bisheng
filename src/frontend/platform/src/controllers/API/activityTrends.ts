import request from "@/controllers/request";
import type { AssetKind, CompanyBoard } from "./companyBoards";
import type { DeliveryCategory } from "./companyProduction";

export type TrendRow = {
  kind: AssetKind | "file" | "version" | "model";
  asset_id: string | null;
  department_id: number | null;
  successful: number;
  failed: number;
  cancelled: number;
  entered: number;
  timed: number;
  active_seconds: number;
  linked: number;
  negative: number;
  eligible_replies: number;
  rated_positive: number;
  rated_negative: number;
  tokens: number | null;
  rounds: number;
  output_category: DeliveryCategory | null;
};
export type TrendPeriod = { month: number; rows: TrendRow[]; files_known: boolean };
export type TrendSeries = { months: TrendPeriod[]; year: TrendPeriod; last90: TrendPeriod };

export type RangeTrends = {
  total: TrendPeriod;
  buckets: (TrendPeriod & { key: string; start_date: string })[];
  undated_deliverables: number;
};

export function getRangeTrends(board: CompanyBoard, detail_range: string) {
  return request.get<unknown, RangeTrends>("/api/v1/company-boards/trends", { params: { board, detail_range } });
}

export interface EmployeeUsage {
  asset_id: string;
  successful: number;
  eligible_replies: number;
  rated_positive: number;
  rated_negative: number;
}

export function getActivityTrends(board: CompanyBoard, year: number, month: number) {
  return request.get<unknown, TrendSeries>("/api/v1/company-boards/trends", { params: { board, year, month } });
}

export function getEmployeeUsage(scope: string) {
  return request.get<unknown, EmployeeUsage[]>("/api/v1/company-boards/employee-usage", { params: { scope } });
}
