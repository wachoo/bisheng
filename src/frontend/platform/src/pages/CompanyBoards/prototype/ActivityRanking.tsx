import { useTranslation } from "react-i18next";
import { useLayerPage } from "../BoardLayerContext";
import { useState } from "react";
import { StateView } from "@bisheng/ui";
import { Outlined } from "bisheng-icons";
import { isExecutionApplicable, type AssetKind, type BoardAsset } from "@/controllers/API/companyBoards";
import type { TrendPeriod } from "@/controllers/API/activityTrends";
import { aggregation, fmt, kindNames, pct } from "./ActivityData";
import { Link, Panel, useText } from "./ActivityWidgets";
import type { PrototypeViewProps } from "./types";

const healthTone: Record<string, string> = { 正常: "ok", 关注: "watch", 异常: "error" };

function HealthHelp() {
  const t = useText();
  const { t: boardText } = useTranslation("companyBoards");
  return (
    <details className="wr-help">
      <summary title={t("健康程度口径")} aria-label={t("查看健康程度口径")}>
        <Outlined.Info aria-hidden />
      </summary>
      <div>
        {boardText("range.healthDefinition")}
        <br />
        {t("绿 · 正常 ≥ 98%")}
        <br />
        {t("黄 · 关注 95% 至不足 98%")}
        <br />
        {t("红 · 异常低于 95%")}
        <br />
        {t("灰 · 暂无执行或未接入监测")}
      </div>
    </details>
  );
}
export function ActivityRanking({
  view,
  point,
  assets = view.data.assets,
  kind = "employee",
  full = false,
}: {
  view: PrototypeViewProps;
  point?: TrendPeriod;
  assets?: BoardAsset[];
  kind?: AssetKind;
  full?: boolean;
}) {
  const t = useText();
  const { data, open } = view;
  const employee = kind === "employee";
  const kindName = t(kindNames[kind]);
  const title = full ? t("数字员工排行") : employee ? t("数字员工使用详榜") : kindName + " · " + t("使用排行");
  const columns = [["uses", "使用次数"], ["approvalRate", "好评率"], ...(employee ? [["health", "健康程度"]] : [])];
  const [sort, setSort] = useState("uses"),
    [dir, setDir] = useState(-1),
    [search, setSearch] = useState(""),
    [page, setPage] = useLayerPage();
  const departments = new Map(data.departments.map((d) => [d.id, d.name]));
  const entries = assets
    .filter((a) => a.kind === kind && isExecutionApplicable(a))
    .map((a) => {
      const m = aggregation(point, a.id);
      const attempts = (m.success || 0) + (m.failed || 0);
      const rate = attempts ? (m.success || 0) / attempts : null;
      const dept = a.department_id == null ? undefined : departments.get(a.department_id);
      return { a, m, uses: m.uses(kind), rate, dept: a.department_name ?? dept ?? "—" };
    });
  const value = (r: (typeof entries)[number]) =>
    sort === "uses" ? r.uses : sort === "approvalRate" ? r.m.rating : r.rate;
  const compare = (a: (typeof entries)[number], b: (typeof entries)[number]) => {
    const v = value(a),
      w = value(b);
    return v === null ? (w === null ? 0 : 1) : w === null ? -1 : (v - w) * dir;
  };
  entries.sort((a, b) => compare(a, b) || (b.uses ?? -1) - (a.uses ?? -1) ||
    a.a.name.localeCompare(b.a.name, "zh-CN") || a.a.id.localeCompare(b.a.id));
  let rank = 0;
  const matches = entries
    .map((r, i) => {
      if (!i || compare(r, entries[i - 1])) rank = i + 1;
      return { ...r, rank };
    })
    .filter((r) => (r.a.name + " " + r.dept).toLowerCase().includes(search.trim().toLowerCase()));
  const pages = Math.max(1, Math.ceil(matches.length / 12)),
    p = Math.min(page, pages);
  const list = full ? matches.slice((p - 1) * 12, p * 12) : matches;
  const result = (
    <div
      id={full ? undefined : "activity-asset-ranking"}
      className={"wr-table-scroll " + (full ? "wr-full" : "wr-mini")}
      tabIndex={0}
      role="region"
      aria-label={title}
    >
      <table className="wr-table">
        <thead>
          <tr>
            <th className="wr-rankno">{t("排名")}</th>
            <th className="wr-name">{kindName}</th>
            {full && <th className="wr-dept">{t("归属部门")}</th>}
            {columns.map(([k, label]) => (
              <th
                scope="col"
                className={"wr-sortcol wr-" + k}
                aria-sort={sort === k ? (dir > 0 ? "ascending" : "descending") : "none"}
                title={k === "approvalRate" ? t("replyRatingScope") : undefined}
                key={k}
              >
                <button
                  className="wr-sort"
                  data-worker-sort={k}
                  onClick={() => {
                    setDir(sort === k ? -dir : -1);
                    setSort(k);
                    setPage(1);
                  }}
                >
                  {t(label)}
                  <span aria-hidden>{sort === k ? (dir > 0 ? "↑" : "↓") : "↕"}</span>
                </button>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {list.map((r) => (
            <tr key={r.a.id}>
              <td className="wr-num">{value(r) === null ? "—" : r.rank}</td>
              <td className="wr-name">
                <Link to={"asset:" + r.a.id} open={open} title={r.a.name}>
                  <span className="wr-asset-label" title={r.a.name}>{r.a.name}</span>
                </Link>
              </td>
              {full && <td className="wr-dept">{r.dept}</td>}
              <td className="wr-num">{fmt(r.uses)}</td>
              <td className="wr-num" title={fmt(r.m.ratings) + " " + t("条回复")}>{pct(r.m.rating)}</td>
              {employee && <td className="wr-health">
                <span
                  className={
                    "wr-status wr-" + (healthTone[r.m.health] ?? "idle")
                  }
                  title={pct(r.rate)}
                >
                  <i />
                  {t(r.m.health)}
                </span>
              </td>}
            </tr>
          ))}
          {!list.length && (
            <tr>
              <td className="al-empty" colSpan={2 + columns.length + Number(full)}>
                <StateView size="inline" title={t(employee ? "没有匹配的数字员工" : "当前筛选范围内暂无记录")} />
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
  const legend = (
    <span className="wr-legend">
      <small>
        {matches.length} {t(employee ? "名" : "项")}
      </small>
      {employee && <HealthHelp />}
      {!full && <Link open={(target) => open(target, kindName)} to={"activity-catalog:" + kind} title={t("展开详榜")} />}
    </span>
  );
  return (
    <>
      {full && (
        <div className="al-toolbar wr-filters">
          <div className="wr-query">
            <input
              className="al-search"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              aria-label={t("搜索数字员工或部门")}
              placeholder={t("搜索数字员工或部门")}
            />
          </div>
        </div>
      )}
      <Panel title={title} action={legend} className={full ? "" : "lv-asset-ranking lv-kind-" + kind}>
        {result}
        {full && (
          <div className="al-paging">
            <span>
              {t("共")} {matches.length} {t("条")}
            </span>
            <div>
              <button className="al-button" disabled={p === 1} onClick={() => setPage(p - 1)}>
                {t("上一页")}
              </button>
              <span>
                {p} / {pages}
              </span>
              <button className="al-button" disabled={p === pages} onClick={() => setPage(p + 1)}>
                {t("下一页")}
              </button>
            </div>
          </div>
        )}
      </Panel>
    </>
  );
}
