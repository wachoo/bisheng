import request from "@/controllers/request";

export type CompanyBoard = "lead" | "monitor";
export type AssetKind = "employee" | "knowledge" | "skill" | "tool";
export type LedgerKind = "goal" | "topic" | "scene" | "release" | "collection";
export type GoalIndicator = "employee" | "scene" | "knowledge";
export type BoardAccess = { lead: boolean; monitor: boolean; manage: boolean; resolve: boolean; assign_asset_department?: boolean };
export type ExecutionObservation = { execution_observation?: "external" };
export const isExecutionApplicable = (asset: ExecutionObservation) => asset.execution_observation !== "external";
export type BoardAsset = ExecutionObservation & { id: string; name: string; kind: AssetKind; topic_id?: string | null; knowledge_category_name?: string | null; description?: string | null; department_id: number | null; department_name?: string | null; override_department_id?: number | null; workbench_department?: boolean; personal_skill?: boolean; published_in_range?: boolean; published_at?: string | null };
export type BoardDepartment = { id: number; name: string };
export type LedgerInput = {
  kind: LedgerKind;
  name: string;
  year: number;
  indicator: GoalIndicator | null;
  asset_key: string | null;
  target: number | null;
  unit: string | null;
  department_id: number | null;
  parent_id: string | null;
  effective_date: string | null;
};
export type LedgerRow = LedgerInput & { id: string; revision: number; is_featured?: boolean };
export type BoardRun = { id: string; asset_id: string; status: string; ended_at: string; active_seconds: number | null };
export type RuntimeMetrics = {
  scope: string; observed_runs: number; successful_tasks: number | null; failed_tasks: number | null;
  active_seconds: number | null; timed_tasks: number; timing_coverage: number | null;
  tool_success: number | null; tool_failure: number | null; skill_calls: number | null;
  knowledge_success: number | null; file_outputs: number | null; code_versions: number | null;
  deliverables: number | null; coverage_note: string; recent_runs: BoardRun[];
  usage: { kind: AssetKind; asset_id: string; count: number }[];
  department_usage: { department_id: number | null; count: number }[];
  detail_access: boolean;
  observed_timing_coverage: number | null;
};
export type SceneUsage = {
  id:string; name:string; topic:string; topic_name?:string; asset_ids?:string[]; department_id:number|null; launched:string|null;
  year:number; last90:number; month:number; positive_rate:number|null; month_positive_rate:number|null;
  month_hours:number|null;month_linked:number;month_negative:number;month_evaluable?:number;last_used:string|null;
};
export type BoardOverview = {
  detail_range?: string;
  scene_asset_links?: Record<string, string[]>;
  scene_service?: {
    uses: number; users: number;
    employees: {
      asset_id: string; name: string; scenes: { id: string; name: string }[];
      uses: number; users: number; monitored: boolean;
    }[];
  } | null;
  scene_usage?: SceneUsage[];
  year: number; month: number | null; cutoff: string; catalog_as_of: string; assets: BoardAsset[]; departments: BoardDepartment[];
  ledger: LedgerRow[]; runtime: RuntimeMetrics;
  strategy: { employee_built: number; employee_built_months?: Record<string, number>; scene_launched: number; knowledge_verified: number; employee_target: number | null; scene_target: number | null; knowledge_planned: number; plans?: { year: number; employee_target:number|null; scene_target:number|null; knowledge_planned:number; employee_built:number; scene_launched:number; knowledge_verified:number }[]; knowledge_categories: {year?:number; id:string; name:string; planned_date:string | null; target:number; completed:number}[] };
  satisfaction: { successful: number; linked: number; negative: number; positive_rate: number | null };
};
const base = "/api/v1/company-boards";
export function getBoardAccess() {
  return request.get<unknown, BoardAccess>(base + "/access");
}

export interface AssetDepartmentItem {
  id: string;
  kind: AssetKind;
  name: string;
  department_id: number | null;
  override_department_id: number | null;
  revision: number;
}

export interface AssetDepartmentChoice extends BoardDepartment {
  parent_id?: number | null;
}

export function getAssetDepartments(
  params: { kind: AssetKind; search: string; page: number; page_size: number; personal_only?: boolean },
  tenant?: number | null,
) {
  return request.get<unknown, { items: AssetDepartmentItem[]; departments: AssetDepartmentChoice[]; total: number }>(
    base + "/asset-departments",
    { params, ...(tenant == null ? {} : { headers: { "X-Management-Tenant": String(tenant) } }) },
  );
}

export function getAssetDepartment(assetId: string) {
  return request.get<unknown, { item: AssetDepartmentItem; departments: AssetDepartmentChoice[] }>(
    base + "/asset-departments/" + encodeURIComponent(assetId),
  );
}

export function saveAssetDepartment(assetId: string, department_id: number | null, revision: number, tenant?: number | null) {
  return request.put<unknown, { revision: number; override_department_id: number | null }>(
    base + "/asset-departments/" + encodeURIComponent(assetId), { department_id, revision },
    tenant == null ? undefined : { headers: { "X-Management-Tenant": String(tenant) } },
  );
}

export function getBoardOverview(board: CompanyBoard, year: number, month: number, detail_range?: string) {
  return request.get<unknown, BoardOverview>(base + "/overview", { params: detail_range ? { board, detail_range } : { board, year, month } });
}
export interface EmployeeConstructionRow {
  asset_key: string;
  name: string;
  department_id: number | null;
  department_name: string | null;
  topic_names: string[];
  effective_date: string;
}
export function getEmployeeConstruction(params: { detail_range: string; department?: string; search: string; page: number; page_size: number }) {
  return request.get<unknown, {data: EmployeeConstructionRow[]; total: number; departments: BoardDepartment[]}>(base + "/employee-construction", { params });
}

export function saveLedger(input: LedgerInput, existing?: LedgerRow) {
  return existing
    ? request.put<unknown, LedgerRow>(base + "/ledger/" + encodeURIComponent(existing.id), { ...input, revision: existing.revision })
    : request.post<unknown, LedgerRow>(base + "/ledger", input);
}
export function getBoardLedger(year: number) {
  return request.get<unknown, LedgerRow[]>(base + "/ledger", { params: {year} });
}
