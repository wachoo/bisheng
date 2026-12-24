import { checkTime, healthStates, joinLedger, outageGroups, scopedAssets, useBoardHealth, usePulseText, type LedgerAsset } from "../BoardHealth";
import { BoardLayerContext } from "../BoardLayerContext";
import { useTranslation } from "react-i18next";
import { Segmented, StateView } from "@bisheng/ui";
import { Outlined } from "bisheng-icons";
import { useContext, type ReactNode } from "react";
import { isExecutionApplicable } from "@/controllers/API/companyBoards";
import { useQuery } from "@tanstack/react-query";
import {
  getMonitoring,
  type MonitorScope,
} from "@/controllers/API/companyMonitoring";
import type { PrototypeViewProps } from "./types";
import {
  assetTarget,
  colors,
  Filters,
  fmt,
  health,
  kindNames,
  ratio,
  useMonitorFilters,
  useMonitorIdentity,
} from "./MonitorParts";
import { MonitorTrend } from "./MonitorTrend";
import { MonitorFeedback } from "./MonitorFeedback";
import "./monitor.css";

export { MonitorDetail } from "./MonitorDetail";

function mergeOptions<T extends { id: string }>(period: T[], current: T[] = []) {
  return [...new Map([...period, ...current].map(row => [row.id, row])).values()];
}

export function useMonitoring(props: PrototypeViewProps, scope: MonitorScope) {
  const user = useMonitorIdentity();
  const { active, range } = useContext(BoardLayerContext);
  const pulse = useBoardHealth();
  const executionScope = scope.kind === "skill" ? { ...scope, kind: "" } : scope;
  const query = useQuery({
    queryKey: ["company-board-monitoring", ...user, props.board, props.period, range, executionScope],
    queryFn: () => getMonitoring(props.board, props.period, executionScope, range),
    enabled: active,
  });
  const available = pulse.data?.filters;
  const period = query.data && {
    assets: scope.kind === "skill" ? [] : query.data.assets,
    days: scope.kind === "skill" ? [] : query.data.days,
    filters: {
      topics: mergeOptions(query.data.filters.topics, available?.topics),
      scenes: mergeOptions(query.data.filters.scenes, available?.scenes)
        .filter(row => !scope.topic || row.topic_id === scope.topic),
    },
  };
  const current = scopedAssets(pulse.assets, scope);
  const ledger = joinLedger(current, period?.assets ?? [], props.data.runtime.usage);
  return { ...query, data: period, ledger, pulse };
}

export function ManagementCards({
  assets,
  execution,
  pending,
  open,
}: {
  assets: LedgerAsset[];
  execution: LedgerAsset[];
  pending?: number;
  open: PrototypeViewProps["open"];
}) {
  const { t } = useTranslation("companyBoards", { keyPrefix: "monitorView" });
  const tr = usePulseText();
  const eligible = execution.filter(isExecutionApplicable);
  const monitored = eligible.filter((a) => a.monitored),
    success = monitored.reduce((n, a) => n + a.success, 0),
    fail = monitored.reduce((n, a) => n + a.failed, 0);
  const abnormal = assets.filter(a => health(a) === "abnormal").length;
  const checked = assets.filter(a => health(a) !== "unknown").length;
  const finished = success + fail;
  const metric = (label: string, value: string, unit: string, note: string, icon: ReactNode, tone: string, target?: string) => {
    const content = (
      <>
        <span className="om-metric-name">{label}{target && <Outlined.ArrowRightUp aria-hidden />}</span>
        <strong>{value}{unit && <em>{unit}</em>}</strong>
        <small>{note}</small>
        <span className="om-metric-icon" aria-hidden>{icon}</span>
      </>
    );
    return target ? (
      <button className="om-metric" data-tone={tone} type="button" data-op-drill={target}
        onClick={() => open("monitor:ledger:" + target, "资产运行台账")}>
        {content}
      </button>
    ) : <div className="om-metric" data-tone={tone}>{content}</div>;
  };
  return (
    <div className="om-metrics">
      {metric(tr("managed"), fmt(assets.length), tr("unit"), tr("checked", { count: checked }) + (pending ? " · " + tr("pending", { count: pending }) : ""),
        <Outlined.Dashboard />, "primary", "all")}
      {metric("运行成功率", ratio(success, finished), "",
        monitored.length ? fmt(finished) + " 次已结束运行" : t("successDefinition"), <Outlined.CheckCircle />, "neutral")}
      {metric("失败次数", monitored.length ? fmt(fail) : "—", monitored.length ? "次" : "",
        monitored.length ? fmt(monitored.filter(a => a.failed > 0).length) + " 项资产有失败记录" : t("noMonitoring"),
        <Outlined.FileSearch />, fail ? "danger" : "neutral")}
      {metric(tr("alerts"), fmt(abnormal), tr("unit"),
        tr("sources", { count: outageGroups(assets).size }) + " · " + tr("reviewing", { count: assets.filter(a => health(a) === "checking").length }),
        <Outlined.Info />, abnormal ? "danger" : "neutral", "abnormal")}
    </div>
  );
}

export function HealthRing({ assets, asOf, open }: { assets: LedgerAsset[]; asOf: string; open: PrototypeViewProps["open"] }) {
  const { t } = useTranslation("companyBoards", { keyPrefix: "monitorView" });
  const tr = usePulseText();
  const total = assets.length;
  const counts = { abnormal: 0, checking: 0, normal: 0, unknown: 0 };
  for (const asset of assets) counts[health(asset)]++;
  let angle = 0;
  const gradient = healthStates
    .flatMap((status) => {
      if (!counts[status]) return [];
      const start = angle;
      angle += (counts[status] / total) * 100;
      return colors[status] + " " + start + "% " + angle + "%";
    })
    .join(",");
  return (
    <section className="om-panel om-health-panel">
      <header>
        <h2 title={tr("definition")}>{tr("title")}</h2>
        <span title={t("assetCount", { total: fmt(total) })}>{tr("ownership")} · {tr("asOf")} {checkTime(asOf)}</span>
        {total > 0 && total === counts.unknown && <small>{tr("noEvidence")}</small>}
      </header>
      <div className="om-health">
        <div
          className="om-ring"
          style={{ background: gradient ? "conic-gradient(" + gradient + ")" : "var(--al-line)" }}
        >
          <div>
            <strong>{ratio(total - counts.unknown, total)}</strong>
            <span title={tr("coverage")}>{tr("coverageRate")}</span>
            <small>{tr("normalShare")} {ratio(counts.normal, total)}</small>
          </div>
        </div>
        <div className="om-legend">
          {healthStates.map((status) => (
            <button
              key={status}
              type="button"
              className="om-legend-row"
              data-op-drill={status}
              onClick={() => open("monitor:ledger:" + status, "资产运行台账")}
            >
              <i style={{ background: colors[status] }} />
              <span>{tr(status)}</span>
              <strong>{fmt(counts[status])}</strong>
              <small>{ratio(counts[status], total)}</small>
            </button>
          ))}
        </div>
      </div>
    </section>
  );
}

function Rankings({
  props,
  assets,
  oneType,
}: {
  props: PrototypeViewProps;
  assets: LedgerAsset[];
  oneType: boolean;
}) {
  const { t } = useTranslation("companyBoards", { keyPrefix: "monitorView" });
  const tr = usePulseText();
  const { params, change } = useMonitorFilters();
  const mode = params.get("om-list") === "leaders" ? "leaders" : "abnormal";
  const abnormal = mode === "abnormal";
  const score = (row: LedgerAsset) => row.kind === "skill" ? row.uses ?? 0 : row.success;
  const rows = abnormal
    ? assets.filter(a => health(a) === "abnormal").sort((a,b) =>
        (a.entry_health?.abnormal_since || "").localeCompare(b.entry_health?.abnormal_since || "") || a.id.localeCompare(b.id))
    : assets.filter(a => health(a) === "normal" && score(a) > 0 && isExecutionApplicable(a))
        .sort((a,b) => score(b) - score(a) || a.id.localeCompare(b.id));
  const selected =
    abnormal || oneType
      ? rows.slice(0, 5)
      : Object.keys(kindNames).flatMap((kind) => rows.find((a) => a.kind === kind) ?? []);
  function emptyMessage() {
    if (!assets.length) return t("noAssets");
    if (assets.every(a => health(a) === "unknown")) return tr("noEvidence");
    return abnormal ? tr("noAlerts") : t("noLeaders");
  }
  const depts = new Map(props.data.departments.map((d) => [d.id, d.name]));
  return (
    <section className="om-panel om-list">
      <header>
        <h2>重点资产</h2>
        <Segmented size="small" aria-label={t("rankingGroup")} value={mode}
          onChange={value => change("list", value)}
          options={[
            { value: "abnormal", label: <span data-op-list-choice="abnormal">{t("abnormalList")}</span> },
            { value: "leaders", label: <span data-op-list-choice="leaders">{t("leadersList")}</span> },
          ]} />
      </header>
      <div data-op-list={mode}>
        <p className="al-caption">
          {tr(abnormal ? "alertOrder" : oneType ? "leaders" : "byKind")}
        </p>
        <div className="om-ranking">
          {selected.length ? (
            selected.map((row) => {
              const num = score(row);
              return (
                <button
                  key={row.id}
                  data-detail={"asset:" + row.id}
                  onClick={() => props.open(assetTarget(row.id), row.name)}
                >
                  <span className="om-asset-title">
                    {row.name}
                    <small>
                      {kindNames[row.kind]} · {depts.get(row.department_id ?? -1) || "待核实"}
                    </small>
                  </span>
                  <strong>
                    {abnormal ? checkTime(row.entry_health?.abnormal_since ?? null) : fmt(num)}
                    <small>{tr(abnormal ? "since" : row.kind === "skill" ? "uses" : "success")}</small>
                  </strong>
                </button>
              );
            })
          ) : (
            <StateView size="inline" className="om-list-empty" title={emptyMessage()} />
          )}
        </div>
      </div>
    </section>
  );
}

function MonthPicker({ props }: { props: PrototypeViewProps }) {
  const { t, i18n } = useTranslation("companyBoards", { keyPrefix: "monitorView" });
  const monthFormat = new Intl.DateTimeFormat(i18n.resolvedLanguage || i18n.language, {
    year: "numeric", month: "long", timeZone: "UTC",
  });
  const current = props.data.catalog_as_of.slice(0, 7);
  const [year, month] = current.split("-").map(Number);
  const months = Array.from(
    { length: Math.max(24, Math.min(12 * (year - Number(props.period.slice(0, 4)) + 1), 12 * 10)) },
    (_, i) => {
      const d = new Date(Date.UTC(year, month - 1 - i, 1));
      return d.toISOString().slice(0, 7);
    },
  );
  if (!months.includes(props.period)) months.push(props.period);
  return (
    <label className="al-month-picker">
      <span>{t("month")}</span>
      <select
        className="al-select"
        data-month
        aria-label={t("monthPicker")}
        value={props.period}
        onChange={(e) => props.changePeriod(e.target.value)}
      >
        {months.map((m) => (
          <option key={m} value={m}>
            {monthFormat.format(new Date(m + "-01T00:00:00Z"))}
          </option>
        ))}
      </select>
    </label>
  );
}
export default function Monitor(props: PrototypeViewProps) {
  const { t } = useTranslation("companyBoards");
  const { scope, change } = useMonitorFilters();
  const query = useMonitoring(props, scope);
  const { pulse, ledger, data: snap } = query;
  const tr = usePulseText();
  return (
    <>
      {!snap ? (
        query.isError ? (
          <p role="alert" className="al-empty">
            运行数据加载失败{" "}
            <button className="al-button" onClick={() => void query.refetch()}>
              重试
            </button>
          </p>
        ) : (
          <p role="status" className="al-empty">
            正在加载运行数据…
          </p>
        )
      ) : (
        <div className="om-dashboard" data-op-view="home/all">
          <div className="om-tools">
            <Filters props={props} scope={scope} change={change} {...snap.filters} />
            <div className="om-tool-actions">
              <MonthPicker props={props} />
              <button className="om-register-link" type="button"
                onClick={() => props.open("strategy:assets:skill", t("assetDepartments.skillDirectory"), {
                  kind: "month", month: props.period,
                })}>
                {t("assetDepartments.skillDirectory")} <Outlined.ArrowRightUp aria-hidden />
              </button>
              <button
                className="om-register-link"
                data-op-drill="all"
                onClick={() => props.open("monitor:ledger:all", "资产运行台账")}
              >
                资产运行台账 <Outlined.ArrowRightUp aria-hidden />
              </button>
            </div>
          </div>
          {pulse.data ? <ManagementCards assets={ledger} execution={snap.assets}
            pending={Object.values(scope).some(Boolean) ? 0 : pulse.data.pending_count} open={props.open} />
            : <p role="status">{tr(pulse.isError ? "error" : "loading")}</p>}
          <div className="om-grid">
            {scope.kind === "skill" ? <p className="al-caption">{tr("skillHint")}</p> : <MonitorTrend snapshot={snap} period={props.period} cutoff={props.data.cutoff} open={props.open} />}
            {pulse.data && <HealthRing assets={ledger} asOf={pulse.data.as_of} open={props.open} />}
            {pulse.data && <Rankings props={props} assets={ledger} oneType={!!scope.kind} />}
            <MonitorFeedback
              props={props}
              scope={scope}
              hasEmployees={snap.assets.some((a) => a.kind === "employee" && isExecutionApplicable(a))}
            />
          </div>
        </div>
      )}
    </>
  );
}
