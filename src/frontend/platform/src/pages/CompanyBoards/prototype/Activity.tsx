import { HealthLabel } from "../BoardHealth";
import { rangeDays } from "../drilldownRange";
import { useTranslation } from "react-i18next";
import { useState } from "react";
import { StateView } from "@bisheng/ui";
import { Outlined } from "bisheng-icons";
import { useSearchParams } from "react-router-dom";
import { ActivityRanking } from "./ActivityRanking";
import "./leaderViews.css";
import Directory, { TOTAL_ASSET_DIRECTORY } from "./ActivityDirectory";
import { isExecutionApplicable, type AssetKind, type BoardOverview } from "@/controllers/API/companyBoards";
import type { TrendPeriod } from "@/controllers/API/activityTrends";
import {
  aggregation,
  fmt,
  kinds,
  kindColors,
  kindNames,
  monthlyReleases,
  sceneAssets,
  tokenDisplay,
  pct,
  useBoardOverview,
  useDetailTrends,
  useBoardTrends,
} from "./ActivityData";
import { Chart, Link, Metric, Options, Panel, Table, TrendNotice, useText } from "./ActivityWidgets";
import type { PrototypeDetailProps, PrototypeViewProps } from "./types";

function Tabs({
  label,
  options,
  value,
  set,
  attribute,
}: {
  label: string;
  options: string[][];
  value: string;
  set: (v: string) => void;
  attribute: string;
}) {
  return (
    <div className="al-tabs" role="group" aria-label={label}>
      {options.map(([key, name]) => (
        <button
          className="al-tab"
          type="button"
          {...{ [attribute]: key }}
          key={key}
          aria-pressed={key === value}
          onClick={() => set(key)}
        >
          {name}
        </button>
      ))}
    </div>
  );
}
function released(data: BoardOverview) {
  if (data.detail_range) {
    const ids = new Set(data.ledger.filter(r => r.kind === "release").map(r => r.asset_key));
    return data.assets.filter(a => a.published_in_range ?? ids.has(a.id));
  }
  const keys = new Set(
    monthlyReleases(data)
      .filter((r) => r.asset_key)
      .map((r) => r.asset_key!),
  );
  return data.assets.filter((a) =>
    a.published_at
      ? a.published_at.slice(0, 7) === data.cutoff.slice(0, 7) && a.published_at <= data.cutoff
      : keys.has(a.id),
  );
}
function source(data: BoardOverview) {
  return data.cutoff.slice(0, 7) === data.catalog_as_of.slice(0, 7) ? data.assets : null;
}
function publishedDirectory(data: BoardOverview) {
  return source(data) ?? data.assets.filter((a) => a.published_at && a.published_at <= data.cutoff);
}
function departmentCounts(data: BoardOverview, point?: TrendPeriod) {
  const fresh = released(data);
  return data.departments.map((d) => {
    const newly = kinds.map((k) => fresh.filter((a) => a.kind === k && a.department_id === d.id).length);
    const m = aggregation(point, undefined, String(d.id));
    return { ...d, newly, uses: kinds.map((k) => m.uses(k)), tokens: m.tokens };
  });
}

function MonthlyComparison({ current, previous, unit }: {
  current: number | null;
  previous: number | null;
  unit: string | ReturnType<typeof tokenDisplay>;
}) {
  const t = useText();
  const label = typeof unit === "string" ? t(unit) : unit.unit;
  const value = typeof unit === "string" ? fmt(previous) : unit.format(previous);
  const direction = current === null || previous === null
    ? null
    : current > previous ? "up" : current < previous ? "down" : "flat";
  const description = direction ? t(`monthTrend.${direction}`) : undefined;
  return (
    <span className="lv-metric-comparison">
      <span>{t("previousMonth")} <b title={typeof unit === "string" ? undefined : unit.exact(previous)}>{value}{previous !== null && " " + label}</b></span>
      {direction && (
        <span className="lv-metric-direction" data-direction={direction} role="img" aria-label={description} title={description}>
          {direction === "up" ? <Outlined.ArrowUp aria-hidden /> : direction === "down" ? <Outlined.ArrowDown aria-hidden /> : <span aria-hidden>—</span>}
        </span>
      )}
    </span>
  );
}

export default function Activity(props: PrototypeViewProps) {
  const { data, open } = props;
  const t = useText(),
    request = useBoardTrends(data, props.board),
    series = request.data,
    month = data.month || 12,
    point = series?.months[month - 1];
  const previousMonth = month === 1 ? 12 : month - 1;
  const previousYear = month === 1 ? data.year - 1 : data.year;
  const priorOverview = useBoardOverview(props.board, previousYear, previousMonth, previousYear >= 2000);
  const priorYearTrends = useBoardTrends(
    { year: previousYear, month: previousMonth },
    props.board,
    month === 1 && previousYear >= 2000,
  );
  const priorPoint = (month === 1 ? priorYearTrends.data : series)?.months[previousMonth - 1];
  const prior = aggregation(priorPoint);
  const [metric, setMetric] = useState("usage"),
    [kind, setKind] = useState("all"),
    [mode, setMode] = useState("assets");
  const [params, setParams] = useSearchParams();
  const rankKind = kinds.find((item) => item === params.get("rank-kind")) ?? "employee";
  function selectRankKind(nextKind: AssetKind) {
    const next = new URLSearchParams(params);
    next.set("rank-kind", nextKind);
    setParams(next, { replace: true });
  }
  const tokens = metric === "tokens",
    group = aggregation(point),
    catalog = source(data),
    newly = released(data);
  const usage = group.uses();
  const display = tokenDisplay(group.tokens ?? prior.tokens, t);
  const previousNew = priorOverview.data ? released(priorOverview.data).length : null;
  const counts = kinds.map((k) => (catalog ? catalog.filter((a) => a.kind === k).length : null)),
    maxCount = Math.max(1, ...counts.map((n) => n || 0));
  const rows = departmentCounts(data, point)
    .map((d) => {
      const values =
        mode === "assets" ? d.newly : mode === "usage" ? d.uses : [d.tokens];
      return {
        ...d,
        values,
        total: values.some((n) => n !== null) ? values.reduce<number>((s, n) => s + (n || 0), 0) : null,
      };
    })
    .sort((a, b) => (b.total ?? -1) - (a.total ?? -1));
  const max = Math.max(1, ...rows.map((r) => r.total || 0));
  const months = Array.from({ length: month }, (_, i) => aggregation(series?.months[i]));
  const link = (id: string, name: string) => <Link open={open} to={id} title={t(name)} />;
  return (
    <section className="al-view al-applications" id="al-adoption" aria-label={t("应用活力")}>
      {request.isError && <TrendNotice retry={request.refetch} />}
      <div className="al-stats al-app-stats al-adoption-metrics">
        <Metric
          name={t("AI 资产总数")}
          value={fmt(catalog?.length)}
          unit={t("项")}
          note={catalog ? undefined : t("历史发布目录缺采")}
          to={TOTAL_ASSET_DIRECTORY}
          detailTitle={t("assetDirectoryTitle")}
          open={open}
        />
        <Metric
          name={t("月度新增资产")}
          value={fmt(newly.length)}
          unit={t("项")}
          note={<MonthlyComparison current={newly.length} previous={previousNew} unit="项" />}
          to="activity-new"
          detailTitle={t("资产台账 · 月度新增")}
          open={open}
        />
        <Metric
          name={t("本月资产使用次数")}
          value={fmt(usage)}
          unit={t("次")}
          note={<MonthlyComparison current={usage} previous={prior.uses()} unit="次" />}
          to="asset-usage"
          detailTitle={t("资产台账 · 使用明细")}
          open={open}
        />
        <Metric
          name={t("本月 Token 总消耗")}
          value={display.format(group.tokens)}
          valueTitle={display.exact(group.tokens)}
          unit={group.tokens === null ? undefined : display.unit}
          note={<MonthlyComparison current={group.tokens} previous={prior.tokens} unit={display} />}
          to="tokens"
          detailTitle={t("Token 消耗")}
          open={open}
        />
      </div>
      <div className="al-adoption-layout al-adoption-revised">
        <Panel title={t("AI 资产使用趋势")} action={link(tokens ? "tokens" : "usage-data:" + kind, "数据明细")}>
          <div className="al-adoption-chart-controls">
            <Tabs
              label={t("使用趋势指标")}
              options={[
                ["usage", t("资产使用次数")],
                ["tokens", t("Token 消耗")],
              ]}
              value={metric}
              set={setMetric}
              attribute="data-chart"
            />
            {!tokens && (
              <Options
                label={t("资产类型")}
                options={[["all", t("全部类型")], ...kinds.map((k) => [k, t(kindNames[k])])]}
                value={kind}
                set={setKind}
              />
            )}
          </div>
          <Chart
            selected={month}
            unit={tokens ? display : t("次")}
            name={t(tokens ? "月度 Token 消耗" : "月度资产使用次数")}
            values={months.map((m) =>
              tokens ? m.tokens : m.uses(kind === "all" ? undefined : (kind as AssetKind)),
            )}
          />
        </Panel>
        <Panel
          className="lv-department-panel"
          title={t("部门贡献与使用")}
          action={
            <span className="lv-actions">
              {link("departments", "部门明细")}{link("strategy:department-ranking", "年度沉淀排行")}
            </span>
          }
        >
          <Tabs
            label={t("部门统计维度")}
            options={[
              ["assets", t("本月新增")],
              ["usage", t("资产使用")],
              ["tokens", t("Token 消耗")],
            ]}
            value={mode}
            set={setMode}
            attribute="data-dept-chart"
          />
          <div className="al-chart-legend">
            {mode === "tokens" ? (
              <span>{display.unit}</span>
            ) : (
              kinds.map((k) => (
                <span key={k}>
                  <i className="al-dot" style={{ background: kindColors[k] }} />
                  {t(kindNames[k])}
                </span>
              ))
            )}
          </div>
          <div className="al-department-rows" tabIndex={0} role="region" aria-label={t("部门贡献与使用")}>
            {!rows.length && <StateView size="inline" title={t("当前筛选范围内暂无记录")} />}
            {rows.map((r) => (
              <button
                key={r.id}
                className="al-department-row"
                onClick={() => open((mode === "assets" ? "activity-new:" : "department:") + r.id, r.name)}
              >
                <span className="lv-department-name" title={r.name}>{r.name}</span>
                <span className="al-bar-track" aria-hidden>
                  {r.values.map((n, i) =>
                    n === null ? null : (
                      <span key={i} style={{ width: (n / max) * 100 + "%", background: kindColors[kinds[i]] }} />
                    ),
                  )}
                </span>
                <strong data-empty={r.total === null || r.total === 0} title={mode === "tokens" ? display.exact(r.total) : undefined}>
                  {mode === "tokens" ? display.format(r.total) : fmt(r.total)}
                </strong>
              </button>
            ))}
          </div>
        </Panel>
        <Panel
          className="lv-composition"
          title={t("AI 资产构成")}
          action={
            <span className="lv-actions">
              {link("app-ranking", "分类使用明细")}{link(TOTAL_ASSET_DIRECTORY, "资产明细")}
            </span>
          }
        >
          <div className="al-bars-list" role="group" aria-label={t("排行资产类型")}>
            {kinds.map((k, i) => (
              <button key={k} type="button" className={"lv-kind-" + k}
                aria-pressed={k === rankKind} aria-controls="activity-asset-ranking" onClick={() => selectRankKind(k)}>
                <span>
                  <i className="al-dot" style={{ background: kindColors[k] }} />
                  {t(kindNames[k])}
                </span>
                <span className="al-bar-track">
                  <span style={{ width: ((counts[i] || 0) / maxCount) * 100 + "%", background: kindColors[k] }} />
                </span>
                <strong data-empty={counts[i] === null || counts[i] === 0}>{fmt(counts[i])}</strong>
              </button>
            ))}
          </div>
        </Panel>
        <ActivityRanking key={rankKind} view={props} point={point} kind={rankKind} assets={publishedDirectory(data)} />
      </div>
    </section>
  );
}

export function ActivityDetail(props: PrototypeDetailProps) {
  const [route, scope] = props.target.split(":");
  if (
    ![
      "asset-usage",
      "usage-data",
      "tokens",
      "departments",
      "usage-ledger",
      "app-ranking",
      "worker-ranking",
      "activity-catalog",
      "activity-new",
    ].includes(route)
  )
    return null;
  return <Detail key={props.target} {...props} route={route} scope={scope} />;
}
function Detail(props: PrototypeDetailProps & { route: string; scope: string }) {
  const { data, open, route, scope } = props,
    t = useText(),
    request = useDetailTrends(props.board),
    series = request.data;
  const { t: boardText } = useTranslation("companyBoards");
  const [kind, setKind] = useState(scope || (route === "app-ranking" ? "employee" : "all")),
    [dept, setDept] = useState("all"),
    [topic, setTopic] = useState("all");
  const point = series?.total;
  const depOptions = [
    ["all", t("全公司")],
    ...data.departments.map((d) => [String(d.id), d.name]),
  ];
  const topics = data.ledger.filter((r) => r.kind === "topic"),
    sceneOwners = new Map(data.ledger.filter((r) => r.kind === "scene").map((r) => [r.id, r.parent_id]));
  const releaseOwners = new Map<string, Set<string>>();
  for (const [scene, topicId] of sceneOwners) {
    if (!topicId) continue;
    for (const asset of sceneAssets(props, new Set([scene]))) {
      const mapped = releaseOwners.get(asset) || new Set<string>();
      mapped.add(topicId);
      releaseOwners.set(asset, mapped);
    }
  }
  const directory = route === "activity-catalog" || route === "activity-new";
  const link = (id: string, name: string) => {
    const params = new URLSearchParams();
    if (id.startsWith("asset:") && !directory) {
      if (dept !== "all") params.set("department", dept);
    }
    return <Link open={open} to={id + (params.size ? "?" + params.toString() : "")} title={name} />;
  };
  const nav = (
    <div className="al-tabs al-register-views" role="group" aria-label={t("资产台账视图")}>
      {[
        ["activity-catalog", "发布目录"],
        ["activity-new", boardText("range.fresh")],
        ["usage-ledger", "使用明细"],
        ["app-ranking", "分类使用榜"],
      ].map(([k, name]) => (
        <button
          key={k}
          className="al-tab"
          aria-pressed={k === route || (k === "usage-ledger" && route === "asset-usage")}
          onClick={() => open(k, t(name))}
        >
          {t(name)}
        </button>
      ))}
    </div>
  );
  const filterKind = (
    <Options
      label={t("资产类型")}
      value={kind}
      set={setKind}
      options={[
        ...(route === "app-ranking" ? [] : [["all", t("全部类型")]]),
        ...kinds.map((k) => [k, t(kindNames[k])]),
      ]}
    />
  );
  const filterDept = <Options label={t("使用部门")} value={dept} set={setDept} options={depOptions} />;
  if (request.isError) return <TrendNotice retry={request.refetch} />;
  if (route === "worker-ranking") return <ActivityRanking view={props} point={point} full />;
  const display = tokenDisplay(aggregation(point).tokens, t);
  const tokenHeader = display.divisor === 1e8 ? "tokenHeadingHundredMillion"
    : display.divisor === 1e6 ? "Token 消耗（百万）" : "productionTokens";
  const tokenCell = (count: number | null) => <span title={display.exact(count)}>{display.format(count)}</span>;
  if (route === "usage-data" || route === "tokens") {
    const tokens = route === "tokens";
    return (
      <Panel title={boardText("range.records")}>
        <Table
          heads={(tokens
            ? [boardText("range.period"), tokenHeader]
            : [boardText("range.period"), "资产使用次数", "AI 交互轮次数（全公司）"]
          ).map(t)}
          rows={(series?.buckets ?? []).map(bucket => {
            const m = aggregation(bucket);
            return [
              bucket.key,
              ...(tokens
                ? [tokenCell(m.tokens)]
                : [
                    fmt(m.uses(scope && kinds.includes(scope as AssetKind) ? (scope as AssetKind) : undefined)),
                    fmt(m.rounds),
                  ]),
            ];
          })}
        />
        <p className="al-caption">
          {t(
            tokens
              ? "仅计入带有真实用量回执的 Web 模型请求。"
              : "交互轮次覆盖正式 Web 助手已结束且具备最终回复的根请求。",
          )}
          {scope === "skill" && " " + t("skillUsageScope")}
        </p>
      </Panel>
    );
  }
  if (route === "departments")
    return (
      <Panel title={t("部门明细")}>
        <Table
          heads={[
            "部门",
            boardText("range.fresh"),
            "员工执行",
            "知识库检索",
            "Skill 使用",
            "工具调用",
            "使用次数",
            tokenHeader,
          ].map(t)}
          rows={departmentCounts(data, point).map((r) => [
            link("department:" + r.id, r.name),
            link("activity-new:" + r.id, fmt(r.newly.reduce((a, b) => a + b, 0))),
            ...r.uses.map((n) => fmt(n)),
            fmt(aggregation(point, undefined, String(r.id)).uses()),
            tokenCell(r.tokens),
          ])}
        />
      </Panel>
    );

  if (directory)
    return (
      <Directory
        props={props}
        point={point}
        days={rangeDays(props.range, data.cutoff, series?.buckets[0]?.start_date)}
        fresh={released(data)}
        published={publishedDirectory(data)}
        nav={nav}
      />
    );
  const assets = data.assets.filter(isExecutionApplicable);
  const group = aggregation(point, undefined, dept);
  const rows = assets
    .filter((a) => (kind === "all" || a.kind === kind) && (topic === "all" || releaseOwners.get(a.id)?.has(topic)))
    .map((a) => {
      const m = aggregation(point, a.id, dept);
      return {
        a,
        m,
        uses: m.uses(a.kind),
        topics:
          topics
            .filter((r) => releaseOwners.get(a.id)?.has(r.id))
            .map((s) => s.name)
            .join("、") || "—",
      };
    })
    .sort((a, b) => (b.uses ?? -1) - (a.uses ?? -1) || a.a.name.localeCompare(b.a.name, "zh-CN"));
  if (route === "app-ranking") {
    let rank = 0;
    const measured = rows.filter((r) => r.uses !== null && r.uses > 0);
    return (
      <>
        {nav}
        <Panel title={t("完整排行")}>
          <div className="al-toolbar al-operations-filters">
            {filterKind}
            {filterDept}
            <Options
              label={t("所属专题")}
              value={topic}
              set={setTopic}
              options={[["all", t("全部专题")], ...topics.map((r) => [r.id, r.name])]}
            />
            {link("worker-ranking", t("数字员工详榜"))}
          </div>
          <Table
            heads={[...["排名", "资产名称", "所属专题", "使用次数", "好评率"].map(t), boardText("pulse.title")]}
            rows={measured.map((r, i) => {
              if (!i || r.uses !== measured[i - 1].uses) rank = i + 1;
              return [
                rank,
                link("asset:" + r.a.id, r.a.name),
                r.topics,
                fmt(r.uses),
                pct(r.m.rating),
                <HealthLabel id={r.a.id} />,
              ];
            })}
          />
        </Panel>
      </>
    );
  }
  return (
    <>
      {nav}
      <div className="al-toolbar">{filterDept}</div>
      <div className="al-info">
        <strong>
          {t("observedUsageTotal")} {fmt(group.uses())} {t("次")}
        </strong>{" "}
        · {t("仅计入已观测的使用事件，一项业务任务可使用多项资产。")}
      </div>
      <div className="al-stats">
        {kinds.map((k, i) => (
          <Metric
            key={k}
            name={t(kindNames[k])}
            value={fmt(group.uses(k))}
            unit={t("次")}
            note={t(["有效业务执行", "成功检索", "skillUsageScope", "成功工具调用"][i])}
            to={k}
            open={(id) => setKind(id)}
          />
        ))}
      </div>
      <Panel
        title={(kind === "all" ? t("全部资产") : t(kindNames[kind as AssetKind])) + " · " + t("使用明细")}
        action={
          <button className="al-link" onClick={() => setKind("all")}>
            {t("查看全部类型")} ↗
          </button>
        }
      >
        <Table
          heads={[...["资产名称", "资产类型", "有效使用（次）", "采集状态"].map(t), boardText("pulse.title")]}
          rows={rows.map((r) => [
            link("asset:" + r.a.id, r.a.name),
            t(kindNames[r.a.kind]),
            fmt(r.uses),
            t(r.uses === null ? "未监测" : "已统计"),
            <HealthLabel id={r.a.id} />,
          ])}
        />
      </Panel>
    </>
  );
}
