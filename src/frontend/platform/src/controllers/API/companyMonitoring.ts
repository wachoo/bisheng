import request from "@/controllers/request";
import type { AssetKind, BoardAsset, CompanyBoard, ExecutionObservation } from "./companyBoards";

export type EntryHealth = {
  status: "normal" | "checking" | "abnormal" | "unknown";
  checked_at: string | null;
  last_reachable_at: string | null;
  abnormal_since: string | null;
  outage_group?: string;
  http_status: number | null;
  latency_ms: number | null;
  evidence_type: string;
  reason: string;
};
export type HealthAsset = BoardAsset & {
  scene_ids: string[];
  topic_ids: string[];
  entry_health: EntryHealth;
};
export type HealthSnapshot = {
  as_of: string;
  pending_count: number;
  assets: HealthAsset[];
  filters?: MonitorSnapshot["filters"];
};
export function getBoardHealth(board: CompanyBoard) {
  return request.get<unknown, HealthSnapshot | { unavailable: true }>("/api/v1/company-boards/health", { params: { board } });
}

export type HealthEvent = {
  status: EntryHealth["status"] | "inactive" | "pending";
  previous: HealthEvent["status"] | null;
  reason: string;
  occurred_at: string;
};
export function getHealthHistory(board: CompanyBoard, assetKey: string) {
  return request.get<unknown, { items: HealthEvent[] }>("/api/v1/company-boards/health/history", {
    params: { board, asset_key: assetKey },
  });
}

export type OperationalKind = Exclude<AssetKind, "skill">;
export type MonitorScope = { topic: string; scene: string; department: string; kind: string };
export type OperationalAsset = ExecutionObservation & {
  id: string;
  kind: OperationalKind;
  name: string;
  department_id: number | null;
  scene_ids: string[];
  monitored: boolean;
  success: number;
  failed: number;
  last: string | null;
};
export type MonitorSnapshot = {
  filters: { topics: { id: string; name: string }[]; scenes: { id: string; name: string; topic_id: string }[] };
  assets: OperationalAsset[];
  days: { day: number | string; success: number; failed: number }[];
};
export type MonitorIssue = {
  run_id: string;
  asset_id: string;
  opened_at: string;
  resolved_at: string | null;
  comment: string | null;
  measure: string | null;
};
export type IssueSnapshot = { pending: number; closed: number; rows: MonitorIssue[]; details: boolean };
export type IssueStage = "pending" | "closed";
export type RunReceipt = {
  id: string;
  asset_id: string;
  status: string;
  ended_at: string;
  active_seconds: number | null;
  department_id: number | null;
  started_at: string | null;
  source: string | null;
  output: string | null;
  issue: { comment: string | null } | null;
  own: boolean;
};
const root = "/api/v1/company-boards/monitoring";

function periodParams(period: string, detail_range?: string) {
  const [year, month] = period.split("-").map(Number);
  return detail_range ? { detail_range } : { year, month };
}
export function getMonitoring(board: CompanyBoard, period: string, scope: MonitorScope, detail_range?: string) {
  return request.get<unknown, MonitorSnapshot>(root, { params: { board, ...periodParams(period, detail_range), ...scope } });
}
export function getMonitorIssues(
  period: string,
  scope: MonitorScope,
  stage: IssueStage,
  offset: number,
  limit: number,
  search = "",
  run_id = "",
  detail_range?: string,
) {
  return request.get<unknown, IssueSnapshot>(root + "/feedback", {
    params: {
      ...periodParams(period, detail_range),
      ...scope,
      stage,
      offset,
      limit,
      search,
      run_id,
    },
  });
}
export function getMonitorRun(period: string, id: string, detail_range?: string) {
  return request.get<unknown, RunReceipt>(root + "/runs/" + encodeURIComponent(id), {
    params: periodParams(period, detail_range),
  });
}
