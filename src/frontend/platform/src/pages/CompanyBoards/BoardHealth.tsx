import { healthResponse } from "@/components/healthResponse";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useMemo, useState, useSyncExternalStore, type ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { userContext } from "@/contexts/userContext";
import { managementRequestScope } from "@/controllers/managementScope";
import { BoardLayerContext } from "./BoardLayerContext";
import type { CompanyBoard } from "@/controllers/API/companyBoards";
import { getBoardHealth, getHealthHistory, type EntryHealth, type HealthAsset, type HealthSnapshot, type MonitorScope, type OperationalAsset } from "@/controllers/API/companyMonitoring";

export const healthStates = ["abnormal", "checking", "normal", "unknown"] as const;
const tone = { normal: "ok", checking: "watch", abnormal: "error", unknown: "idle", excluded: "idle" };
const order = { normal: 3, checking: 2, abnormal: 1, unknown: 0, excluded: -1 };
interface BoardHealth {
  data?: HealthSnapshot;
  assets: Map<string, HealthAsset>;
  isError: boolean;
  refetch: () => void;
}
const HealthContext = createContext<BoardHealth>({ assets: new Map(), isError: false, refetch: () => undefined });
function subscribe(listener: () => void) {
  window.addEventListener("bisheng:management-scope-changed", listener);
  return () => window.removeEventListener("bisheng:management-scope-changed", listener);
}

type HealthResult = { snapshot?: HealthSnapshot; unavailable: boolean };
function unavailableSnapshot(previous?: HealthSnapshot): HealthSnapshot | undefined {
  if (!previous) return undefined;
  return {
    ...previous,
    assets: previous.assets.map(asset => ({
      ...asset,
      entry_health: {
        status: "unknown", reason: "collector_error", evidence_type: "unknown",
        checked_at: null, last_reachable_at: null, abnormal_since: null, http_status: null, latency_ms: null,
      },
    })),
  };
}

export function HealthProvider({ board, children }: { board: CompanyBoard; children: ReactNode }) {
  const { user } = useContext(userContext);
  const scope = useSyncExternalStore(subscribe, managementRequestScope, managementRequestScope);
  const t = usePulseText();
  const cache = useQueryClient();
  const queryKey = ["company-boards", "health", user?.user_id, user?.tenant_id, scope, board];
  const { data, isError, refetch } = useQuery<HealthResult>({
    queryKey,
    queryFn: async () => {
      const response = await getBoardHealth(board);
      if (!("unavailable" in response)) return { snapshot: response, unavailable: false };
      // This flag is returned only after authorization. Never reuse data after an actual request failure.
      const previous = cache.getQueryState<HealthResult>(queryKey);
      const snapshot = previous?.status === "success" ? unavailableSnapshot(previous.data?.snapshot) : undefined;
      return { snapshot, unavailable: true };
    },
    staleTime: 60_000,
    refetchInterval: 60_000,
    retry: false,
  });
  const value = useMemo(() => {
    const snapshot = isError ? undefined : data?.snapshot;
    const assets = new Map(snapshot?.assets.map(row => [row.id, row]));
    return { data: snapshot, assets, isError: isError || !!data && !snapshot, refetch };
  }, [data, isError, refetch]);
  return <HealthContext.Provider value={value}>
    {!isError && data?.unavailable && <div role="alert" className="al-info">
      <strong>{t("catalogFailed")}</strong>{" "}
      {value.data && <>{t("lastCatalog")} <time dateTime={value.data.as_of}>{checkTime(value.data.as_of)}</time>{" "}</>}
      <button className="al-link" type="button" onClick={() => void refetch()}>{t("refresh")}</button>
    </div>}
    {children}
  </HealthContext.Provider>;
}

export function useBoardHealth() {
  return useContext(HealthContext);
}

export function usePulseText() {
  return useTranslation("companyBoards", { keyPrefix: "pulse" }).t;
}

export function checkTime(time: string | null) {
  if (!time || Number.isNaN(Date.parse(time))) return "—";
  return new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Shanghai", dateStyle: "short", timeStyle: "medium" }).format(new Date(time));
}

export function useAssetHealth() {
  const { data, assets } = useBoardHealth();
  const status = (id: string) => assets.get(id)?.entry_health?.status ?? (data && !assets.has(id) ? "excluded" : "unknown");
  return {
    status,
    rank: (id: string) => order[status(id)],
  };
}

export function HealthLabel({ id, details = false }: { id: string; details?: boolean }) {
  const t = usePulseText();
  const { data, assets, isError } = useBoardHealth();
  const item = assets.get(id)?.entry_health;
  const status = useAssetHealth().status(id);
  const proof = item ? [
    t("proof." + item.evidence_type, { defaultValue: t("unknown") }),
    item.reason && item.reason !== "ok" && item.reason !== "recent_success" && t("reason." + item.reason, { defaultValue: "" }),
    healthResponse(item, t),
    item.checked_at && checkTime(item.checked_at),
  ].filter(Boolean).join(" · ") : "";
  const snapshotTime = data && t("asOf") + " " + checkTime(data.as_of);
  return <span className={"wr-status wr-" + tone[status] + (details ? " wr-details" : "")} title={[snapshotTime, proof].filter(Boolean).join(" · ")}>
    <i />{t(!data && isError ? "error" : status)}
    {details && proof && <small> · {proof}</small>}
    {details && item?.last_reachable_at && <small> · {t("last")} {checkTime(item.last_reachable_at)}</small>}
    {details && item?.abnormal_since && <small> · {t("since")} {checkTime(item.abnormal_since)}</small>}
  </span>;
}

export function HealthHistory({ id, board }: { id: string; board: CompanyBoard }) {
  const [expanded, setExpanded] = useState(false);
  const { user } = useContext(userContext);
  const { active } = useContext(BoardLayerContext);
  const scope = useSyncExternalStore(subscribe, managementRequestScope, managementRequestScope);
  const t = usePulseText();
  const query = useQuery({
    queryKey: ["company-boards", "health-history", user?.user_id, user?.tenant_id, scope, board, id],
    queryFn: () => getHealthHistory(board, id),
    enabled: active && expanded,
    refetchInterval: 60_000,
    retry: false,
  });
  const label = (status: string) => t(status === "inactive" || status === "pending" ? "events." + status : status);
  return <details className="al-caption" onToggle={e => setExpanded(e.currentTarget.open)}>
    <summary className="al-link">{t("history")}</summary>
    {expanded && (query.isError
      ? <button className="al-link" type="button" onClick={() => void query.refetch()}>{t("retry")}</button>
      : !query.data ? t("loading") : !query.data.items.length ? t("noChanges")
      : <ol>{query.data.items.map((item, index) => <li key={index}>
          <time dateTime={item.occurred_at}>{checkTime(item.occurred_at)}</time>
          {" · "}{item.previous && label(item.previous) + " → "}
          {label(item.status)}
          {" "}{t("reason." + item.reason, { defaultValue: "" })}
        </li>)}</ol>)}
  </details>;
}

export type LedgerAsset = Omit<OperationalAsset, "kind"> & Pick<HealthAsset, "kind"> & {
  entry_health?: EntryHealth;
  uses?: number;
};

// Group only the currently visible failures. Never infer a shared cause from a URL or status code.
export function outageGroups(assets: LedgerAsset[]) {
  const groups = new Map<string, LedgerAsset[]>();
  for (const asset of assets) {
    const health = asset.entry_health;
    if (health?.status !== "abnormal") continue;
    const key = health.outage_group ? "group:" + health.outage_group : "asset:" + asset.id;
    const members = groups.get(key);
    if (members) members.push(asset);
    else groups.set(key, [asset]);
  }
  return groups;
}

export function scopedAssets(assets: Map<string, HealthAsset>, scope: MonitorScope) {
  return [...assets.values()].filter(row =>
    (!scope.topic || row.topic_id === scope.topic || row.topic_ids?.includes(scope.topic)) &&
    (!scope.scene || row.scene_ids.includes(scope.scene)) &&
    (!scope.department || String(row.department_id) === scope.department) &&
    (!scope.kind || row.kind === scope.kind));
}

export function joinLedger(current: HealthAsset[], period: OperationalAsset[], usage: {asset_id: string; count: number}[]) {
  const execution = new Map(period.map(row => [row.id, row]));
  const counts = new Map(usage.map(row => [row.asset_id, row.count]));
  return current.map((row): LedgerAsset => {
    const run = execution.get(row.id);
    return {
      ...row,
      monitored: run?.monitored ?? false, success: run?.success ?? 0, failed: run?.failed ?? 0, last: run?.last ?? null,
      uses: counts.get(row.id),
    };
  });
}
