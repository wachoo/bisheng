import request from "@/controllers/request";

export interface ProductionRange {
  start_date?: string;
  end_date?: string;
}

export interface WorkHoursPage {
  active_seconds: number | null;
  timed_runs: number;
  deliverables: number | null;
  total: number;
  data: {
    employee_name: string | null;
    ended_at: string;
    status: "success" | "failed";
    active_seconds: number | null;
  }[];
}

export type DeliveryCategory = "word" | "spreadsheet" | "presentation" | "pdf" | "document" | "image" | "page" | "archive" | "other";
export type DeliverySource = "assistant" | "workflow" | "workbench";

export interface DeliveryPage {
  deliverables: number | null;
  files_known: boolean;
  categories: { category: DeliveryCategory | null; count: number }[];
  total: number;
  data: {
    employee_name: string | null;
    occurred_at: string | null;
    source?: DeliverySource | null;
    format?: string | null;
    kind: "file" | "version";
    category: DeliveryCategory | null;
  }[];
}

interface PageParams extends ProductionRange {
  page: number;
  page_size: number;
}

export function getWorkHours(params: PageParams) {
  return request.get<unknown, WorkHoursPage>("/api/v1/company-boards/work-hours", { params });
}
export function getDeliverables(params: PageParams) {
  return request.get<unknown, DeliveryPage>("/api/v1/company-boards/deliverables", { params });
}
