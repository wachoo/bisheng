import { HealthHistory, HealthLabel, useBoardHealth, usePulseText } from "../BoardHealth";
import { rangeDays, skillPeriod } from "../drilldownRange";
import { BoardLayerContext, useLayerPage } from "../BoardLayerContext";
import { Fragment, useContext, useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { userContext } from "@/contexts/userContext";
import { isExecutionApplicable } from "@/controllers/API/companyBoards";
import {
  getAssetActivity,
  type SubjectRun,
} from "@/controllers/API/companySubjects";
import {
  aggregation,
  fmt,
  kinds,
  kindNames,
  pct,
  tokenDisplay,
  useDetailTrends,
} from "./ActivityData";
import { Link, Panel, Table, useText } from "./ActivityWidgets";
import { annualReleases, releaseKind } from "./StrategyModel";
import { stamp } from "./MonitorParts";
import type { PrototypeDetailProps } from "./types";

const results: Record<string, string> = {
  success: "成功",
  failed: "失败",
  cancelled: "已取消",
};
const dateTime = (s: string | null) =>
  s ? stamp(s.endsWith("Z") || s.includes("+") ? s : s + "Z") : "—";
type Series = {
  date: string;
  success: number;
  failed: number;
  entered: number | null;
}[];
function Trend({
  series,
  known,
  worker = false,
  skill = false,
}: {
  series: Series;
  known: boolean;
  worker?: boolean;
  skill?: boolean;
}) {
  if (!known)
    return (
      <div className={worker ? "wm-empty" : "al-empty"}>
        暂无可核对的运行数据
      </div>
    );
  const max = Math.max(
    1,
    ...series.map((d) => d.success + d.failed + (d.entered ?? 0)),
  );
  return (
    <div
      className={worker ? "wm-chart" : "va-chart"}
      role="img"
      aria-label="分期运行趋势"
    >
      {series.map((d, i) => {
        const good = skill ? (d.entered ?? 0) : d.success,
          all = good + d.failed,
          label =
            i % Math.ceil(series.length / 8) === 0 ? d.date : "";
        return worker ? (
          <div
            key={d.date}
            className="wm-bar"
            title={d.date + " 成功 " + good + "，失败 " + d.failed}
          >
            <span className="wm-val">{all || ""}</span>
            <span className="wm-column">
              <i
                className="wm-stack"
                style={{ height: (all / max) * 100 + "%" }}
              >
                <i className="wm-bar-fail" style={{ flex: d.failed }} />
                <i className="wm-bar-ok" style={{ flex: good }} />
              </i>
            </span>
            <small>{label}</small>
          </div>
        ) : (
          <div
            key={d.date}
            className="va-bin"
            title={skill ? d.date + " · Skill " + fmt(d.entered) : d.date + " 有效 " + good + "，失败 " + d.failed}
          >
            <div>
              <b>{skill ? fmt(d.entered) : all || ""}</b>
              <i
                style={{
                  height: (77 * all) / max + "%",
                  background: all
                    ? "linear-gradient(to top,#439d8e " +
                      (100 * good) / all +
                      "%,#d9896e 0%)"
                    : undefined,
                }}
              />
            </div>
            <span>{label}</span>
          </div>
        );
      })}
    </div>
  );
}
function Definitions({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="va-details">
      {rows.map(([label, value]) => (
        <Fragment key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </Fragment>
      ))}
    </dl>
  );
}
function Card({
  title,
  hint,
  children,
}: {
  title: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <article className="va-card">
      <div className="va-title">
        <h2>{title}</h2>
        <span>{hint}</span>
      </div>
      {children}
    </article>
  );
}
function Asset(
  props: PrototypeDetailProps & { id: string; params: URLSearchParams },
) {
  const pulse = useBoardHealth();
  const tr = usePulseText();
  const { data, id, params, open } = props,
    asset = data.assets.find((a) => a.id === id) ?? pulse.assets.get(id);
  const statusLine = <div>
    <p className="al-caption">{tr("title")} · <HealthLabel id={id} details /></p>
    <HealthHistory id={id} board={props.board} />
  </div>;
  const { t } = useTranslation("activityCharts");
  const { t: tBoard } = useTranslation("companyBoards");
  const { active } = useContext(BoardLayerContext);
  const [status, setStatus] = useState(""),
    [search, setSearch] = useState(""),
    [page, setPage] = useLayerPage();
  const dep = params.get("department") || "";
  const depName = (key: string | number | null) =>
    data.departments.find((d) => String(d.id) === String(key))?.name ||
    "部门待归属";
  const { user } = useContext(userContext);
  const query = useQuery({
    queryKey: [
      "company-boards",
      "asset",
      user?.tenant_id,
      user?.user_id,
      props.board,
      id,
      props.period,
      props.range,
      dep,
      status,
      search,
      page,
    ],
    queryFn: () =>
      getAssetActivity(
        props.board,
        id,
        data.year,
        data.month || 12,
        "month",
        dep,
        status,
        search,
        page,
        props.range,
      ),
    enabled: !!asset && active && isExecutionApplicable(asset),
  });
  const trends = useDetailTrends(props.board, !!asset && isExecutionApplicable(asset));
  if (!asset) return <p className="al-empty">当前资产目录中未找到此资产。</p>;
  const owner = asset.department_id;
  const reportingOwner = data.departments.find(department => department.id === owner);
  const ownerName = asset.department_name ?? reportingOwner?.name ?? tBoard("assetDepartments.unassigned");
  const ownerField = reportingOwner && ownerName === reportingOwner.name
    ? <Link to={"department:" + owner + "?view=published"} open={open} title={ownerName} />
    : ownerName;
  const ownerLabel = tBoard("assetDepartments.field");
  const skill = asset.kind === "skill";
  const profile = props.registers
    .filter((r) => r.kind === "asset-profile" && r.parent_id === id)
    .sort((a, b) => b.date.localeCompare(a.date))[0];
  const description = profile?.fields.description || asset.description || "—";
  const personal = skill && asset.personal_skill;
  const skillContent = personal ? <Card title={tBoard("assetDepartments.personalSkill")}>
    <Definitions rows={[[tBoard("assetDepartments.skillName"), asset.name], [ownerLabel, ownerField]]} />
    <p className="va-note mt-3">{tBoard("assetDepartments.personalUsageRule")}</p>
  </Card> : skill && <Card title={tBoard("assetDepartments.skillContent")}>
    <Definitions rows={[
      [ownerLabel, ownerField],
      [tBoard("assetDepartments.skillDescription"), asset.description || "—"],
    ]} />
  </Card>;
  if (!isExecutionApplicable(asset)) {
    return <Panel title={asset.name}>
      {statusLine}
      <Definitions rows={[[ownerLabel, ownerField]]} />
      <p className="al-empty">{tr("unobserved")}</p>
    </Panel>;
  }
  const period = trends.data?.total;
  const m = aggregation(period, id, dep || "all"),
    snap = query.data;
  if (query.isError)
    return (
      <>
        {statusLine}
        {skill ? skillContent : <Definitions rows={[[ownerLabel, ownerField]]} />}
        <p className="al-empty">
          <button className="al-link" onClick={() => void query.refetch()}>
            运行明细读取失败 · 重试
          </button>
        </p>
      </>
    );
  const dates = snap?.series ?? [],
    known = !!snap?.known,
    worker = asset.kind === "employee",
    kb = asset.kind === "knowledge";
  const success = dates.reduce(
      (n, d) => n + (skill ? (d.entered ?? 0) : d.success),
      0,
    ),
    failed = dates.reduce((n, d) => n + d.failed, 0),
    total = success + failed;
  const range = dep ? depName(dep) : t("全部使用部门");
  const days = rangeDays(props.range, data.cutoff, dates[0]?.date);
  const controls = (
    <div className="al-toolbar">
      {statusLine}
      {!skill && (
        <span className="al-caption">
          {kindNames[asset.kind]} · {range}
        </span>
      )}
      {!skill && <span className="inline-flex flex-wrap items-center gap-2">{ownerLabel} {ownerField}</span>}
      {dep && (
        <Link
          to={"department:" + dep + "?view=usage"}
          open={open}
          title={depName(dep) + " · 资产使用"}
        />
      )}
    </div>
  );
  const linkRun = (r: SubjectRun) => (
    <Link to={"monitor:run:" + r.id} open={open} title="单次执行">
      {r.id}
    </Link>
  );
  const wmKpi = (name: string, value: string, hint: string) => (
    <div className="wm-kpi">
      <span>{name}</span>
      <strong>{value}</strong>
      <small>{hint}</small>
    </div>
  );
  const pages = Math.max(1, Math.ceil((snap?.total || 0) / 8));
  const scenes = new Set(
    data.ledger
      .filter(
        (r) =>
          r.kind === "release" &&
          r.asset_key === id &&
          r.effective_date &&
          r.effective_date <= data.cutoff,
      )
      .map((r) => r.parent_id),
  );
  props.registers
    .filter(
      (r) =>
        r.kind === "scene-asset" &&
        r.fields.asset === id &&
        r.date <= data.cutoff &&
        (!r.fields.end || r.fields.end >= data.cutoff),
    )
    .forEach((r) => scenes.add(r.parent_id));
  for (const [scene, assets] of Object.entries(data.scene_asset_links ?? {})) {
    if (assets.includes(id)) scenes.add(scene);
    else scenes.delete(scene);
  }
  const related = data.ledger.filter(
    (r) => r.kind === "scene" && scenes.has(r.id),
  );
  const directTopic = data.ledger.find(r => r.kind === "topic" && r.id === asset?.topic_id);
  const attachments = (related.length > 0 || directTopic) && (
    <Card title="关联专题与场景">
      <Table
        heads={["建设专题", "应用场景"]}
        rows={[...(directTopic && !related.some(scene => scene.parent_id === directTopic.id)
          ? [[<Link to={(props.board === "monitor" ? "topic-operations:" : "strategy:topic:") + directTopic.id}
              title={directTopic.name} open={open} />, "—"]]
          : []), ...related.map((s) => {
          const topic = data.ledger.find((r) => r.id === s.parent_id);
          return [
            topic && (
              <Link
                to={(props.board==="monitor"?"topic-operations:":"strategy:topic:")+topic.id}
                title={topic.name}
                open={open}
              />
            ),
            <Link to={(props.board==="monitor"?"monitor:scene:":"strategy:scene:")+s.id} title={s.name} open={open} />,
          ];
        })]}
      />
    </Card>
  );
  if (worker)
    return (
      <>
        {controls}
        <section className="wm" data-wm-main>
          <div className="wm-head">
            <h2>数字员工运行监控</h2>
            <span className="wm-badge"><HealthLabel id={id} /></span>
          </div>
          <div className="wm-summary">
            {wmKpi(
              "执行总数",
              fmt(known ? total : null),
              "本期已结束执行（次）",
            )}
            {wmKpi(
              "作业工时",
              fmt(m.hours),
              "成功及失败任务的主动工时（小时）",
            )}
            {wmKpi("好评率", pct(m.rating), fmt(period ? m.ratings : null) + " " + t("条回复"))}
            {wmKpi(
              "执行成功率",
              pct(total ? success / total : null),
              "成功 " +
                fmt(known ? success : null) +
                " / 失败 " +
                fmt(known ? failed : null),
            )}
          </div>
          <div className="wm-grid">
            <article className="wm-panel">
              <div className="wm-panel-title">
                <h2>执行趋势</h2>
                <span className="wm-legend">
                  <i />
                  成功 <i />
                  失败
                </span>
              </div>
              <Trend series={dates} known={known} worker />
            </article>
            <article className="wm-panel wm-latest">
              <div className="wm-panel-title">
                <h2>最近一次执行</h2>
              </div>
              {snap?.latest ? (
                <Definitions
                  rows={[
                    ["执行编号", linkRun(snap.latest)],
                    ["开始时间", dateTime(snap.latest.start)],
                    ["结束时间", dateTime(snap.latest.end)],
                    ["处理结果", results[snap.latest.status]],
                  ]}
                />
              ) : (
                <div className="wm-empty">
                  {!data.runtime.detail_access
                    ? "当前账号可查看汇总"
                    : "暂无可查阅执行"}
                </div>
              )}
            </article>
          </div>
          <article className="wm-panel wm-log">
            <div className="wm-panel-title">
              <h2>执行记录</h2>
              <div className="wm-tools">
                <label>
                  结果{" "}
                  <select
                    data-wm-filter
                    value={status}
                    onChange={(e) => {
                      setPage(1);
                      setStatus(e.target.value);
                    }}
                  >
                    <option value="">全部</option>
                    {Object.entries(results).map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                </label>
                <input
                  data-wm-search
                  aria-label="搜索执行编号或时间"
                  placeholder="搜索编号或时间"
                  value={search}
                  onChange={(e) => {
                    setPage(1);
                    setSearch(e.target.value);
                  }}
                />
              </div>
            </div>
            <Table
              heads={["执行编号", "开始时间", "结束时间", "结果"]}
              rows={(snap?.rows || []).map((r) => [
                linkRun(r),
                dateTime(r.start),
                dateTime(r.end),
                results[r.status],
              ])}
            />
            {snap?.total != null && (
              <div className="wm-pager">
                <span>共 {snap.total} 条</span>
                <span>
                  <button
                    disabled={page === 1}
                    onClick={() => setPage(page - 1)}
                  >
                    上一页
                  </button>{" "}
                  {page} / {pages}{" "}
                  <button
                    disabled={page >= pages}
                    onClick={() => setPage(page + 1)}
                  >
                    下一页
                  </button>
                </span>
              </div>
            )}
          </article>
        </section>
        {attachments}
      </>
    );
  const noReceipts = personal && snap && !known;
  const bucket = personal && dates.length ? skillPeriod(props.range, dates[0].date, data.cutoff) : "day";
  const periods = bucket === "day" ? dates : dates.map(d => ({
    ...d, date: d.date.slice(0, bucket === "year" ? 4 : 7),
  }));
  const recorded = personal ? periods.filter(d => d.entered != null) : periods;
  const verb = skill ? "使用" : kb ? "检索" : "调用";
  const kpi = (name: string, value: string, unit = "") => (
    <div className="va-kpi">
      <span>{name}</span>
      <b>
        {value}
        <small>{unit}</small>
      </b>
    </div>
  );
  const rank =
    known && success > 0
      ? 1 +
        data.assets.filter(
          (a) =>
            a.kind === "knowledge" &&
            (aggregation(period, a.id, dep || "all").uses("knowledge") ?? 0) >
              success,
        ).length
      : null;
  return (
    <>
      {controls}
      <section className="va" data-va-single>
        <div className="va-kpis" data-skill={skill || undefined}>
          {kpi(
            skill ? "使用次数" : "有效" + verb,
            fmt(known ? success : null),
            "次",
          )}
          {kpi(
            "日均" + (skill ? "" : "有效") + verb,
            fmt(known && days ? success / days : null),
            "次 / 日",
          )}
          {skill
            ? kpi("最近使用日期", dateTime(snap?.last ?? null).split(" ")[0])
            : kb
              ? kpi("知识库热度名次", fmt(rank))
              : kpi("失败调用", fmt(known ? failed : null), "次")}
          {!skill && kpi(verb + "成功率", pct(total ? success / total : null))}
        </div>
        <div className={skill ? "" : "va-columns"}>
          <Card title={verb + "趋势"} hint={range}>
            {noReceipts
              ? <p className="al-empty">{tBoard("assetDepartments.noSkillRecords")}</p>
              : <Trend series={periods} known={known} skill={skill} />}
          </Card>
          {!skill && (
            <Card title={kb ? "知识库运行" : "工具运行"}>
              <Definitions
                rows={[
                  [tr("title"), <HealthLabel id={id} />],
                  ["统计范围", range],
                  [
                    "成功 / 失败",
                    known ? success + " / " + failed + " 次" : "—",
                  ],
                  ["最近" + verb + "日期", dateTime(snap?.last ?? null)],
                ]}
              />
            </Card>
          )}
        </div>
        {skill ? skillContent : (kb || profile || asset.description) && (
          <Card title="业务说明">
            <Definitions
              rows={[
                kb ? ["业务分类", asset.knowledge_category_name || "未归类"] : ["业务方向", profile?.fields.direction || "尚未登记"],
                ["说明", description],
              ]}
            />
          </Card>
        )}
        {skill && (
          <Card title="使用明细" hint={range}>
            <Table
              heads={["日期", "使用次数"]}
              rows={known ? recorded.map((d) => [
                bucket === "month" && !props.range.startsWith("dates:") ? (
                  <button className="al-link" type="button"
                    onClick={() => open(props.target, asset.name, { kind: "month", month: d.date })}>
                    {d.date} · {tBoard("assetDepartments.dailyUsage")}
                  </button>
                ) : d.date,
                fmt(d.entered),
              ]) : []}
            />
          </Card>
        )}
        {attachments}
      </section>
    </>
  );
}
function Department(
  props: PrototypeDetailProps & { id: string; params: URLSearchParams },
) {
  const { data, id, params, open } = props;
  const [tab, setTab] = useState(params.get("view") || "usage"),
    [kind, setKind] = useState("all"),
    [search, setSearch] = useState("");
  const trends = useDetailTrends(props.board);
  const usage = tab === "usage";
  const point = trends.data?.total;
  const text = useText();
  const display = tokenDisplay(aggregation(point).tokens, text);
  const tokens = aggregation(point, undefined, id).tokens;
  const { t } = useTranslation("companyBoards");
  const owner = (n: number | null) =>
    n == null
      ? "部门待归属"
      : data.departments.find((d) => d.id === n)?.name || "部门待归属";
  const catalog = new Map(data.assets.map(a => [a.id, a]));
  const additions = ["new", "year"].includes(tab);
  const pool = additions && props.board === "monitor" ? data.assets.filter(a => a.published_in_range)
    : additions ? annualReleases(data).filter(row => row.department_id?.toString() === id).map(row => ({
        id: row.asset_key ?? row.id, kind: releaseKind(row),
        name: (row.asset_key && catalog.get(row.asset_key)?.name) || row.name,
        department_id: row.department_id, published_at: row.effective_date,
      }))
    : data.assets;
  const items = pool
    .filter(
      (a) =>
        (kind === "all" || a.kind === kind) &&
        a.name.toLowerCase().includes(search.trim().toLowerCase()),
    )
    .map((a) => {
      const facts = aggregation(point, a.id, id),
        used = a.kind ? facts.uses(a.kind) : null,
        failures = facts.rows
          .filter((r) => r.kind === a.kind)
          .reduce((n, r) => n + r.failed, 0);
      return { a, used, failures };
    })
    .filter(({ a, used, failures }) =>
      usage
        ? !!used || failures > 0
        : a.department_id?.toString() === id,
    )
    .sort(
      (a, b) =>
        (b.used || 0) - (a.used || 0) ||
        a.a.name.localeCompare(b.a.name, "zh-CN"),
    );
  return (
    <>
      <div className="al-toolbar">
        {[
          ["new", t("range.fresh")],
          ["published", "累计发布"],
          ["usage", "资产使用"],
        ].map(([k, n]) => (
          <button
            key={k}
            className="al-button"
            aria-pressed={tab === k || (k === "new" && tab === "year")}
            onClick={() => setTab(k)}
          >
            {n}
          </button>
        ))}
        {usage && <span className="al-caption" title={display.exact(tokens)}>
          {text("productionTokens")} · {display.format(tokens)}{tokens !== null && " " + display.unit}
        </span>}
      </div>
      <Panel
        title={
          (usage
            ? "使用资产"
            : ["new", "year"].includes(tab)
              ? t("range.fresh")
                : "累计已发布") +
          " · " +
          items.length +
          " 项"
        }
      >
        <div className="al-toolbar">
          <div className="al-filter">
            {["all", ...kinds].map((k) => (
              <button
                key={k}
                aria-pressed={kind === k}
                onClick={() => setKind(k)}
              >
                {k === "all" ? "全部" : kindNames[k as keyof typeof kindNames]}
              </button>
            ))}
          </div>
          <input
            className="al-search"
            placeholder="搜索资产名称"
            aria-label="搜索资产名称"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </div>
        <Table
          heads={
            usage
              ? [
                  "资产名称",
                  "类型",
                  "发布部门",
                  "使用次数",
                  ...(kind === "skill" ? [] : ["失败（次）"]),
                  t("pulse.title"),
                ]
              : ["资产名称", "类型", "首次发布部门", "首次发布日期", t("pulse.title")]
          }
          rows={items.map(({ a, used, failures }) => [
            catalog.has(a.id) ? <Link
              to={
                "asset:" +
                a.id +
                (usage ? "?department=" + id : "")
              }
              title={a.name}
              open={open}
            /> : a.name,
            a.kind ? kindNames[a.kind] : "—",
            a.department_id == null ? (
              owner(null)
            ) : (
              <Link
                to={"department:" + a.department_id + "?view=published"}
                open={open}
                title={owner(a.department_id)}
              />
            ),
            ...(usage
              ? [
                  fmt(used),
                  ...(kind === "skill"
                    ? []
                    : [a.kind === "skill" ? "—" : fmt(failures)]),
                ]
              : [a.published_at || "—"]),
            <HealthLabel id={a.id} />,
          ])}
        />
      </Panel>
      <p className="al-info">
        {usage
          ? "按执行或调用发生时的使用部门归集。"
          : "按资产首次正式发布时的部门归集。"}
      </p>
    </>
  );
}
export function SubjectDetail(props: PrototypeDetailProps) {
  const { t } = useTranslation("boardPlans");
  const [target, query] = props.target.split("?"),
    split = target.indexOf(":"),
    id = target.slice(split + 1),
    params = new URLSearchParams(query);
  const department = target.startsWith("department:") ? id : params.get("department");
  if (department && !props.data.departments.some(d => String(d.id) === department))
    return <p className="al-empty">{t("departmentUnavailable")}</p>;
  return target.startsWith("asset:") ? (
    <Asset {...props} id={id} params={params} />
  ) : (
    <Department {...props} id={id} params={params} />
  );
}
