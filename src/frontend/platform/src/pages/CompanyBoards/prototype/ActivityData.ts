import { BoardLayerContext } from "../BoardLayerContext";
import { useContext } from "react";
import { useQuery } from "@tanstack/react-query";
import type { PrototypeViewProps } from "./types";
import { getMonitoring, type MonitorSnapshot } from "@/controllers/API/companyMonitoring";
import { userContext } from "@/contexts/userContext";
import { getBoardOverview, type AssetKind, type BoardOverview, type CompanyBoard } from "@/controllers/API/companyBoards";
import { getActivityTrends, getRangeTrends, getEmployeeUsage, type TrendPeriod, type TrendRow } from "@/controllers/API/activityTrends";

export const kinds: AssetKind[] = ["employee", "knowledge", "skill", "tool"];
export const kindNames = { employee: "数字员工", knowledge: "知识库", skill: "Skill", tool: "工具/MCP" };
export const kindColors = {
  employee: "var(--al-blue)",
  knowledge: "var(--al-teal)",
  skill: "var(--al-slate)",
  tool: "var(--al-amber)",
};
export const topicColors = ["var(--al-blue)", "var(--al-teal)", "var(--al-slate)", "var(--al-amber)"];

export function sceneAssets(props: PrototypeViewProps, sceneIds: Set<string>) {
  const { data, registers } = props;
  const inherited = new Set([...sceneIds].filter(id => !data.scene_asset_links?.[id]));
  const ids = new Set(
    data.ledger
      .filter(
        (r) =>
          r.kind === "release" &&
          !!r.parent_id &&
          inherited.has(r.parent_id) &&
          r.effective_date &&
          r.effective_date <= data.cutoff &&
          r.asset_key,
      )
      .map((r) => r.asset_key as string),
  );
  for (const r of registers)
    if (
      r.kind === "scene-asset" &&
      !!r.parent_id &&
      inherited.has(r.parent_id) &&
      r.date <= data.cutoff &&
      (!r.fields.end || r.fields.end >= data.cutoff) &&
      r.fields.asset
    )
      ids.add(r.fields.asset);
  for (const scene of sceneIds) {
    for (const key of data.scene_asset_links?.[scene] ?? []) ids.add(key);
  }
  return ids;
}

export function associatedAssets(props: PrototypeViewProps, topic: string) {
  const scenes = props.data.ledger.filter((row) => row.kind === "scene" && row.parent_id === topic);
  const ids = sceneAssets(props, new Set(scenes.map((scene) => scene.id)));
  for (const asset of props.data.assets) if (asset.topic_id === topic) ids.add(asset.id);
  return ids;
}

export function useEmployeeUsage(scope: string, enabled: boolean) {
  const { active } = useContext(BoardLayerContext);
  const { user } = useContext(userContext);
  return useQuery({
    queryKey: ["company-boards", "employee-usage", user?.user_id, user?.tenant_id, scope],
    queryFn: () => getEmployeeUsage(scope),
    enabled: enabled && active,
    staleTime: 60000,
  });
}
export function useTopicMonitoring(props: PrototypeViewProps, enabled: boolean) {
  const { active, range } = useContext(BoardLayerContext);
  const { user } = useContext(userContext);
  const scope = { topic: "", scene: "", department: "", kind: "" };
  return useQuery<MonitorSnapshot>({
    queryKey: ["company-board-monitoring", user?.tenant_id, user?.user_id, props.board, props.period, range, scope],
    queryFn: () => getMonitoring(props.board, props.period, scope, range),
    enabled: enabled && active,
    staleTime: 60000,
  });
}

export function useBoardOverview(board: CompanyBoard, year: number, month: number, enabled: boolean) {
  const { active, range } = useContext(BoardLayerContext);
  const { user } = useContext(userContext);
  return useQuery({
    queryKey: ["company-boards", "overview", user?.user_id, user?.tenant_id, board, year, month, range],
    queryFn: () => getBoardOverview(board, year, month, range),
    keepPreviousData: true,
    enabled: enabled && active,
  });
}

export function useBoardTrends(
  { year, month }: Pick<BoardOverview, "year" | "month">,
  board: CompanyBoard,
  enabled = true,
) {
  const { active, range } = useContext(BoardLayerContext);
  const { user } = useContext(userContext);
  return useQuery({
    queryKey: ["company-boards", "trends", user?.user_id, user?.tenant_id, board, year, month, range],
    queryFn: () => getActivityTrends(board, year, month || 12),
    enabled: enabled && active,
    staleTime: 60000,
  });
}

export function useDetailTrends(board: CompanyBoard, enabled = true) {
  const { active, range = "all" } = useContext(BoardLayerContext);
  const { user } = useContext(userContext);
  return useQuery({
    queryKey: ["company-boards", "detail-trends", user?.user_id, user?.tenant_id, board, range],
    queryFn: () => getRangeTrends(board, range),
    enabled: active && enabled,
    staleTime: 60000,
  });
}

export function aggregation(period?: TrendPeriod, asset?: string, department = "all") {
  const rows = (period?.rows || []).filter(
    (r) =>
      (!asset || r.asset_id === asset) &&
      (department === "all" || r.department_id?.toString() === department),
  );
  const count = (
    group: TrendRow[],
    field: keyof Pick<
      TrendRow,
      "successful" | "entered" | "failed" | "timed" | "active_seconds" | "eligible_replies" | "rated_positive" | "rated_negative"
    >,
  ) => group.reduce((total, row) => total + row[field], 0);
  const employees = rows.filter((r) => r.kind === "employee");
  const success = count(employees, "successful"),
    failed = count(employees, "failed"),
    timed = count(employees, "timed");
  // Company totals count each reply at the employee level, even if several assets assisted it.
  const ratedRows = asset ? rows : employees;
  const ratings = count(ratedRows, "eligible_replies");
  const explicitPositive = count(ratedRows, "rated_positive");
  const negativeRatings = count(ratedRows, "rated_negative");
  const hasEvents = rows.length > 0;
  const fileRows = rows.filter((row) => row.kind === "file");
  const files = hasEvents && (period?.files_known || fileRows.length > 0) ? count(fileRows, "successful") : null;
  const versions = hasEvents
    ? count(
        rows.filter((r) => r.kind === "version"),
        "successful",
      )
    : null;
  const uses = (kind?: AssetKind) => {
    const assets = rows.filter(r => kinds.includes(r.kind as AssetKind) && (!kind || r.kind === kind));
    if (!hasEvents || (kind === "skill" && !assets.some(r => r.entered > 0))) return null;
    return assets.reduce((total, row) => total + (row.kind === "skill" ? row.entered : row.successful), 0);
  };
  const attempts = success + failed;
  const healthy = attempts ? success / attempts : null;
  const metered = rows.filter((r) => r.tokens !== null);
  const tokens = metered.length ? metered.reduce((sum, r) => sum + (r.tokens ?? 0), 0) : null;
  const rounds = employees.length ? employees.reduce((sum, r) => sum + r.rounds, 0) : null;
  const deliveries = (files ?? 0) + (versions ?? 0);
  const confirmedDeliveries = deliveries > 0 || files !== null ? deliveries : null;
  const outputs = rows.filter((r) => (r.kind === "file" || r.kind === "version") && r.successful > 0);
  return {
    rows,
    uses,
    files,
    versions,
    tokens,
    rounds,
    outputs,
    deliveries: confirmedDeliveries,
    deliveriesPartial: period?.files_known === false && confirmedDeliveries !== null,
    success: hasEvents ? success : null,
    failed: hasEvents ? failed : null,
    hours: timed ? count(employees, "active_seconds") / 3600 : null,
    timed,
    timerCoverage: attempts ? timed / attempts : null,
    rating: replyApprovalRate(ratings, negativeRatings),
    ratings,
    explicitPositive,
    defaultPositive: ratings - explicitPositive - negativeRatings,
    negativeRatings,
    health: healthy === null ? "未监测" : healthy >= 0.98 ? "正常" : healthy >= 0.95 ? "关注" : "异常",
  };
}
export function replyApprovalRate(eligibleReplies: number, negatives: number) {
  return eligibleReplies > 0 ? (eligibleReplies - negatives) / eligibleReplies : null;
}
export function monthlyReleases(data: BoardOverview) {
  return data.ledger.filter(
    (r) =>
      r.kind === "release" &&
      r.effective_date &&
      r.effective_date <= data.cutoff &&
      r.effective_date.slice(0, 7) === data.cutoff.slice(0, 7),
  );
}
export const HOURS_PER_PERSON_DAY = 8;
export const EFFICIENCY_YUAN_PER_PERSON_DAY = 2000;

export function personDaysForHours(hours: number | null) {
  return hours === null ? null : hours / HOURS_PER_PERSON_DAY;
}

export function formatLaborEfficiency(personDays: number | null, locale: string | undefined) {
  return personDays === null ? "—" : new Intl.NumberFormat(locale, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(personDays * EFFICIENCY_YUAN_PER_PERSON_DAY);
}

export function fmt(n: number | null | undefined, digits = 2) {
  return n == null || !Number.isFinite(n)
    ? "—"
    : new Intl.NumberFormat("zh-CN", {
        maximumFractionDigits:
          Math.abs(n) > 0 && Math.abs(n) < 10 ** -digits
            ? Math.min(8, 1 - Math.floor(Math.log10(Math.abs(n))))
            : digits,
      }).format(n);
}
export const pct = (n: number | null | undefined) => (n == null ? "—" : fmt(n * 100, 1) + "%");

// Keep raw counts for ordering, bar widths and comparison. Scale only the labels.
export function tokenDisplay(total: number | null, t: (key: string) => string) {
  const divisor = (total ?? 0) >= 1e8 ? 1e8 : (total ?? 0) >= 1e6 ? 1e6 : 1;
  const rawUnit = t("tokenUnit");
  return {
    divisor,
    unit: divisor === 1e8 ? t("tokenHundredMillion") : divisor === 1e6 ? t("productionMillionTokens") : rawUnit,
    format: (n: number | null) => fmt(n === null ? null : n / divisor),
    exact: (n: number | null) => n === null || divisor === 1 ? undefined : fmt(n) + " " + rawUnit,
  };
}
