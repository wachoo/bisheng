import { useTranslation } from "react-i18next";
import { useContext, type ReactNode } from "react";
import { useLocation, useSearchParams } from "react-router-dom";
import { userContext } from "@/contexts/userContext";
import type { AssetKind } from "@/controllers/API/companyBoards";
import { type LedgerAsset, usePulseText } from "../BoardHealth";
import type { MonitorScope } from "@/controllers/API/companyMonitoring";
import type { PrototypeViewProps } from "./types";

export type Health = NonNullable<LedgerAsset["entry_health"]>["status"];
export const colors: Record<Health, string> = {
  abnormal: "color-mix(in srgb, rgb(var(--danger)) 64%, rgb(var(--text-3)))",
  checking: "color-mix(in srgb, rgb(var(--warning)) 64%, rgb(var(--text-3)))",
  normal: "color-mix(in srgb, rgb(var(--success)) 64%, rgb(var(--text-3)))",
  unknown: "rgb(var(--border-deep))",
};
export const kindNames: Record<AssetKind, string> = {
  employee: "数字员工",
  knowledge: "知识库",
  tool: "工具／MCP",
  skill: "Skill",
};
export const fmt = (value: number) => value.toLocaleString("zh-CN");
export const ratio = (num: number, den: number) => (den ? ((num / den) * 100).toFixed(1) + "%" : "—");
export function health(row: LedgerAsset): Health {
  return row.entry_health?.status ?? "unknown";
}
export function assetTarget(id: string) {
  const query = new URLSearchParams({ window: "month" });
  return "asset:" + id + "?" + query.toString();
}
export function stamp(utc: string | null) {
  if (!utc) return "—";
  return new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Asia/Shanghai",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(new Date(utc));
}
export function useMonitorIdentity() {
  const { user } = useContext(userContext);
  return [user?.tenant_id, user?.user_id];
}
export function useMonitorFilters(fixedTopic?: string) {
  const [params, setParams] = useSearchParams();
  const { state } = useLocation();
  const scope: MonitorScope = {
    topic: fixedTopic ?? params.get("om-topic") ?? "",
    scene: params.get("om-scene") ?? "",
    department: params.get("om-department") ?? "",
    kind: params.get("om-kind") ?? "",
  };
  function change(key: keyof MonitorScope | string, value: string) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        if (value) next.set("om-" + key, value);
        else next.delete("om-" + key);
        if (key === "topic") next.delete("om-scene");
        if (key !== "page") next.delete("om-page");
        return next;
      },
      { replace: true, state },
    );
  }
  function setHealth(entry: string, value: string) {
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev);
        next.set("om-ledger-entry", entry);
        next.set("om-ledger-health", value);
        next.delete("om-page");
        return next;
      },
      { replace: true, state },
    );
  }
  return { scope, change, params, setHealth };
}
export function Panel({ title, extra, children }: { title: string; extra?: ReactNode; children: ReactNode }) {
  return (
    <section className="al-panel">
      <div className="al-panel-head">
        <h3>{title}</h3>
        {extra}
      </div>
      <div className="al-panel-body">{children}</div>
    </section>
  );
}
export function DataTable({
  headers,
  rows,
  empty = "没有匹配的记录",
}: {
  headers: ReactNode[];
  rows: ReactNode[][];
  empty?: string;
}) {
  return (
    <div className="al-table-wrap">
      <table>
        <thead>
          <tr>
            {headers.map((v, i) => (
              <th key={i}>{v}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length ? (
            rows.map((row, i) => (
              <tr key={i}>
                {row.map((v, j) => (
                  <td key={j}>{v}</td>
                ))}
              </tr>
            ))
          ) : (
            <tr>
              <td className="al-empty" colSpan={headers.length}>
                {empty}
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
export function Pager({
  page,
  total,
  size = 12,
  setPage,
}: {
  page: number;
  total: number;
  size?: number;
  setPage: (page: number) => void;
}) {
  const pages = Math.max(1, Math.ceil(total / size));
  return (
    <div className="al-paging">
      <span>共 {fmt(total)} 项</span>
      <div>
        <button className="al-button" data-op-step="-1" disabled={page <= 1} onClick={() => setPage(page - 1)}>
          上一页
        </button>
        <span>
          {page} / {pages}
        </span>
        <button className="al-button" data-op-step="1" disabled={page >= pages} onClick={() => setPage(page + 1)}>
          下一页
        </button>
      </div>
    </div>
  );
}
export function Filters({
  props,
  scope,
  change,
  topics,
  scenes,
  fixedTopic = false,
}: {
  props: PrototypeViewProps;
  scope: MonitorScope;
  change: (key: string, v: string) => void;
  topics: { id: string; name: string }[];
  scenes: { id: string; name: string }[];
  fixedTopic?: boolean;
}) {
  const { t } = useTranslation("companyBoards", { keyPrefix: "monitorView" });
  const controls: {
    key: keyof MonitorScope;
    title: string;
    all: string;
    items: { id: string; name: string }[];
  }[] = [
    ...(!fixedTopic ? [{ key: "topic" as const, title: "专题", all: "全部专题", items: topics }] : []),
    { key: "scene", title: "业务场景", all: "全部场景", items: scenes },
    {
      key: "department",
      title: "归属部门",
      all: "全部部门",
      items: props.data.departments.map((d) => ({ id: String(d.id), name: d.name })),
    },
    {
      key: "kind",
      title: "资产类型",
      all: "全部类型",
      items: Object.entries(kindNames).map(([id, name]) => ({ id, name })),
    },
  ];
  return (
    <div className="al-toolbar al-operations-filters" role="group" aria-label={t("filters")}>
      {controls.map((c) => (
        <label key={c.key} className="al-revision-select">
          {c.title}
          <select
            className="al-select"
            data-op-field={c.key === "kind" ? "type" : c.key}
            value={scope[c.key]}
            onChange={(e) => change(c.key, e.target.value)}
          >
            <option value="">{c.all}</option>
            {c.items.map((item) => (
              <option key={item.id} value={item.id}>
                {item.name}
              </option>
            ))}
          </select>
        </label>
      ))}
    </div>
  );
}

export function HealthHelp() {
  const t = usePulseText();
  return (
    <details className="wr-help op-health-help">
      <summary aria-label={t("rules")} title={t("rules")}>?</summary>
      <div style={{ whiteSpace: "normal", width: "19em" }}>{t("definition")}<br />{t("coverage")}</div>
    </details>
  );
}
