import { useEffect, useRef, useState, type CSSProperties } from "react";
import { Outlined } from "bisheng-icons";
import { useTranslation } from "react-i18next";
import "./leaderViews.css";
import { isExecutionApplicable, type BoardAsset } from "@/controllers/API/companyBoards";
import type { MonitorSnapshot } from "@/controllers/API/companyMonitoring";
import { health } from "./MonitorParts";
import { aggregation, associatedAssets, fmt, formatLaborEfficiency, pct, personDaysForHours, tokenDisplay, topicColors, useBoardTrends, useDetailTrends, useTopicMonitoring } from "./ActivityData";
import { Chart, Link, Metric, Panel, Table, TrendNotice, useText } from "./ActivityWidgets";
import { countDeliveryTypes, deliveryTypeLabels } from "./deliveryTypes";
import { EmployeeUsageCloud } from "./EmployeeUsageCloud";
import type { PrototypeDetailProps, PrototypeViewProps } from "./types";

function deliveryBreakdown(metrics: ReturnType<typeof aggregation>, t: (key: string) => string) {
  if (metrics.deliveries === null) return undefined;
  const counts = countDeliveryTypes(metrics.outputs.map(row => ({ category: row.output_category, count: row.successful })));
  const summary = Array.from(deliveryTypeLabels, ([category, label]) => ({ label, count: counts.get(category) ?? 0 }))
    .filter(row => row.count > 0)
    .sort((a, b) => b.count - a.count)
    .slice(0, 3)
    .map(({ label, count }) => t(label) + " " + fmt(count));
  if (metrics.deliveriesPartial) summary.unshift(t("delivery.confirmed"));
  return summary.join(" · ");
}

function topicSummary(props: PrototypeViewProps, id: string, snapshot?: MonitorSnapshot) {
  const ids = associatedAssets(props, id);
  const scoped = props.data.assets.filter((a) => a.kind !== "skill" && ids.has(a.id));
  if (!snapshot) return { count: scoped.length, abnormal: null, unknown: null };
  const scopedIds = new Set(scoped.filter(isExecutionApplicable).map((asset) => asset.id));
  const monitored = snapshot.assets.filter((asset) => asset.monitored && scopedIds.has(asset.id));
  return {
    count: scoped.length,
    abnormal: scopedIds.size > 0 && !monitored.length ? null : monitored.filter((a) => health(a) === "异常").length,
    unknown: scopedIds.size - monitored.length,
  };
}
export default function Impact(props: PrototypeViewProps) {
  const { data, open } = props;
  const { i18n, t: activityText } = useTranslation("activityCharts");
  const t = useText();
  const query = useBoardTrends(data, props.board),
    series = query.data;
  const monitoring = useTopicMonitoring(
    props,
    data.ledger.some((r) => r.kind === "topic"),
  );
  const month = data.month || 12;
  const totals = aggregation(series?.year),
    point = series?.months[month - 1],
    current = aggregation(point);
  const personDays = personDaysForHours(totals.hours);
  const efficiencyText = formatLaborEfficiency(personDays, i18n.resolvedLanguage)
    + (personDays === null ? "" : " " + t("currencyYuan"));
  const months = Array.from({ length: month }, (_, i) => aggregation(series?.months[i]));
  const target = (id: string) => () =>
    open(
      id.startsWith("labor") ? id : "deliveries:" + month,
      id.startsWith("labor") ? t("数字员工总工时") : t("交付物产出明细"),
    );
  const topics = data.ledger.filter((r) => r.kind === "topic"),
    topicList = useRef<HTMLDivElement>(null);
  const [scrollable, setScrollable] = useState({ up: false, down: false });
  useEffect(() => {
    const el = topicList.current;
    if (!el) return;
    const check = () => setScrollable({
      up: el.scrollTop > 1,
      down: el.scrollTop + el.clientHeight < el.scrollHeight - 1,
    });
    const observer = new ResizeObserver(check);
    observer.observe(el);
    Array.from(el.children).forEach(child => observer.observe(child));
    el.addEventListener("scroll", check, { passive: true });
    check();
    return () => {
      el.removeEventListener("scroll", check);
      observer.disconnect();
    };
  }, [topics.length]);
  return (
    <section id="al-business" className="al-view" aria-label={t("业务赋能")}>
      {query.isError && <TrendNotice retry={query.refetch} />}
      {monitoring.isError && <TrendNotice retry={monitoring.refetch} />}
      <div className="al-stats">
        <Metric
          name={t("数字员工服务次数")}
          value={fmt(totals.success)}
          unit={t("次")}
          open={open}
          to="applications:year"
          detailTitle={t("年度数字员工服务明细")}
        />
        <Metric
          name={t("数字员工总工时")}
          value={fmt(totals.hours)}
          unit={t("小时")}
          note={<span className="lv-efficiency">{t("laborEfficiency")} <b>{efficiencyText}</b></span>}
          open={open}
          to="labor:year"
        />
        <Metric
          name={t("年度交付物产出")}
          value={fmt(totals.deliveries)}
          unit={t("件")}
          note={deliveryBreakdown(totals, activityText)}
          open={open}
          to="deliveries:year"
          detailTitle={t("交付物产出明细")}
        />
        <Metric
          name={t("好评率")}
          value={pct(totals.rating)}
          note={totals.ratings > 0 && (
            <span title={fmt(totals.ratings) + " " + t("条回复") + " · " + t("replyRatingScope")}>
              {[
                t("explicitPositive") + " " + fmt(totals.explicitPositive),
                t("defaultPositive") + " " + fmt(totals.defaultPositive),
                t("negativeReplies") + " " + fmt(totals.negativeRatings),
              ].join(" · ")}
            </span>
          )}
          open={open}
          to="ratings"
          detailTitle={t("业务服务好评率")}
        />
      </div>
      <div className="al-business-overview">
        <Panel
          className="lv-cloud-panel"
          title={t("数字员工使用分布")}
          action={<Link to="applications" open={open} title={t("数字员工明细")} />}
        >
          <EmployeeUsageCloud view={props} />
        </Panel>
        <section className="al-panel al-topic-control">
          <div className="al-panel-head">
            <h3>{t("业务专题")}</h3>
            <div className="al-topic-controls">
              <Link open={open} to="topic-register" title={t("专题台账")} />
              {[-1, 1].map((d) => (
                <button
                  key={d}
                  data-topic-scroll={d}
                  aria-label={t(d < 0 ? "向上查看专题" : "向下查看专题")}
                  disabled={d < 0 ? !scrollable.up : !scrollable.down}
                  onClick={() => {
                    const el = topicList.current;
                    el?.scrollBy({ top: d * el.clientHeight * 0.85, behavior: "auto" });
                  }}
                >
                  {d < 0 ? <Outlined.Up aria-hidden /> : <Outlined.Down aria-hidden />}
                </button>
              ))}
            </div>
          </div>
          <div className="al-topic-scroll" ref={topicList} role="region" aria-label={t("业务专题列表")} data-single={topics.length === 1}>
            {!topics.length && <p className="al-empty">{t("暂无已登记专题")}</p>}
            {topics.map((r, index) => {
              const m = topicSummary(props, r.id, monitoring.data);
              return (
                <button
                  key={r.id}
                  className="al-topic-entry"
                  style={{ "--topic-color": topicColors[index % topicColors.length] } as CSSProperties}
                  data-detail={"topic-operations:" + r.id}
                  onClick={() => open("topic-operations:" + r.id, r.name)}
                >
                  <div className="al-topic-summary-title">
                    <h3>{r.name}</h3>
                    <span className="al-topic-entry-arrow">{t("查看运行")} <Outlined.ArrowRightUp aria-hidden /></span>
                  </div>
                  <div className="al-topic-counts">
                    <div>
                      <strong>{m.count}</strong>
                      <span>{t("运行管理资产")}</span>
                    </div>
                    <div data-alert={!!m.abnormal}>
                      <strong>{fmt(m.abnormal)}</strong>
                      <span>{t("异常资产")}</span>
                    </div>
                  </div>
                </button>
              );
            })}
          </div>
        </section>
        <div className="al-production-charts">
          <Panel
            title={t("作业工时")}
            action={
              <button
                className="al-production-value"
                data-detail={"labor:" + month}
                onClick={target("labor:" + month)}
              >
                {fmt(current.hours)}
                <small>
                  {t("小时")} · {month} {t("月")} ↗
                </small>
              </button>
            }
          >
            <Chart
              name={t("作业工时")}
              unit={t("小时")}
              selected={month}
              values={months.map((m) => m.hours)}
              line={{
                name: t("好评率"),
                unit: "%",
                percent: true,
                values: months.map((m) => (m.rating === null ? null : m.rating * 100)),
              }}
            />
          </Panel>
          <Panel
            title={t("交付物产出")}
            action={
              <button
                className="al-production-value"
                data-detail={"deliveries:" + month}
                onClick={target("deliveries:" + month)}
              >
                {fmt(current.deliveries)}
                <small>
                  {t("件")} · {month} {t("月")} ↗
                </small>
              </button>
            }
          >
            <Chart
              name={t("交付物产出")}
              unit={t("件")}
              selected={month}
              values={months.map((m) => m.deliveries)}
              line={{
                name: t("Token 消耗"),
                unit: tokenDisplay(current.tokens ?? months[month - 2]?.tokens ?? null, t),
                values: months.map((m) => m.tokens),
              }}
            />
          </Panel>
        </div>
      </div>
    </section>
  );
}

export function ImpactDetail(props: PrototypeDetailProps) {
  const { target, data, open } = props;
  const { t: boardText } = useTranslation("companyBoards");
  const t = useText(),
    query = useDetailTrends(props.board, target.startsWith("ratings") || target.startsWith("applications"));
  const [needle, setNeedle] = useState(""),
    [topic, setTopic] = useState("all");
  const [route, scope] = target.split(":");
  const monitoring = useTopicMonitoring(
    props,
    route === "topic-scenes" || (route === "topic-register" && data.ledger.some((r) => r.kind === "topic")),
  );
  const series = query.data;
  const point = series?.total;
  const topics = data.ledger.filter((r) => r.kind === "topic");
  if (query.isError) return <TrendNotice retry={query.refetch} />;
  if (monitoring.isError) return <TrendNotice retry={monitoring.refetch} />;
  if (route === "ratings")
    return (
      <Panel
        title={t("好评率")}
        action={
          <strong>
            {t("好评率")} {pct(aggregation(point).rating)}
          </strong>
        }
      >
        <Table
          heads={[boardText("range.period"), t("好评率")]}
          rows={(series?.buckets ?? []).map(bucket => [bucket.key, pct(aggregation(bucket).rating)])}
        />
      </Panel>
    );
  if (route === "topic-register")
    return (
      <Panel
        title={t("建设与运行")}
        action={<Link open={open} to="strategy:special" title={t("sceneDevelopmentDetails")} />}
      >
        <Table
          heads={[boardText("range.planYear"), "专题", "年度计划资产", "年度已上线", "本期运行管理资产", "本期异常资产", "未监测"].map(t)}
          rows={topics.map((r) => {
            const scenes = new Set(
              data.ledger.filter((s) => s.kind === "scene" && s.parent_id === r.id).map((s) => s.id),
            );
            const plan = data.ledger.filter((s) => s.kind === "release" && s.parent_id && scenes.has(s.parent_id));
            const stat = topicSummary(props, r.id, monitoring.data);
            return [
              String(r.year),
              <Link key={r.id} to={"topic-operations:" + r.id} title={r.name} open={open} />,
              plan.length,
              plan.filter((s) => s.effective_date && s.effective_date <= data.cutoff).length,
              stat.count,
              fmt(stat.abnormal),
              fmt(stat.unknown),
            ];
          })}
        />
      </Panel>
    );
  if (route === "topic-scenes") {
    const measured = new Map((data.scene_usage || []).map((r) => [r.id, r]));
    const included = new Map<string,{id:string;name:string}>();
    data.ledger.filter(s=>s.kind==="scene" && s.parent_id===scope && s.effective_date && s.effective_date<=data.cutoff)
      .forEach(s=>included.set(s.id,s));
    for(const r of measured.values()) if(r.topic===scope) included.set(r.id,r);
    if(props.board==="monitor") monitoring.data?.filters.scenes.filter(s=>s.topic_id===scope).forEach(s=>included.set(s.id,s));
    const scenes = [...included.values()]
      .sort(
        (a, b) =>
          (measured.get(b.id)?.month ?? -1) - (measured.get(a.id)?.month ?? -1) ||
          a.name.localeCompare(b.name, "zh-CN"),
      );
    return (
      <Panel title={t("场景使用与评价")}>
        <Table
          heads={["场景", "有效使用次数", "作业工时（小时）", "好评率"].map(t)}
          rows={scenes.map((s) => {
            const m = measured.get(s.id);
            return [
              <Link open={open} to={(props.board==="monitor"?"monitor:scene:":"strategy:scene:") + s.id} title={s.name} />,
              fmt(m?.month),
              fmt(m?.month_hours),
              pct(m?.month_positive_rate),
            ];
          })}
        />
        <p className="al-caption">{t("仅计入能归属到场景的执行。使用共用资产且未指定场景的任务保留为未归属。")}</p>
      </Panel>
    );
  }
  if (route !== "applications") return null;
  const dep = (a: BoardAsset) => data.departments.find((d) => d.id === a.department_id)?.name || "—";
  const assets = data.assets
    .filter(
      (a) =>
        a.kind === "employee" &&
        isExecutionApplicable(a) &&
        (topic === "all" || associatedAssets(props, topic).has(a.id)) &&
        (a.name + dep(a)).toLowerCase().includes(needle.toLowerCase()),
    )
    .map((a) => ({ a, m: aggregation(point, a.id) }))
    .sort((a, b) => (b.m.success ?? -1) - (a.m.success ?? -1));
  return (
    <>
      <div className="al-toolbar">
        <div className="al-filter">
          {[{ id: "all", name: t("全部") }, ...topics].map((r) => (
            <button key={r.id} aria-pressed={topic === r.id} onClick={() => setTopic(r.id)}>
              {r.name}
            </button>
          ))}
        </div>
        <input
          className="al-search"
          placeholder={t("搜索数字员工或部门")}
          aria-label={t("搜索数字员工或部门")}
          value={needle}
          onChange={(e) => setNeedle(e.target.value)}
        />
      </div>
      <Panel
        title={t("数字员工任务明细")}
        action={
          <span className="al-caption">
            {t("成功执行合计")}{" "}
            {assets.some((r) => r.m.success !== null)
              ? fmt(assets.reduce((s, r) => s + (r.m.success || 0), 0))
              : "—"}{" "}
            {t("次")}
          </span>
        }
      >
        <Table
          heads={["数字员工", "归属部门", "所属专题", "成功执行数（次）", "交付物（件）", "好评率"].map(t)}
          rows={assets.map(({ a, m }) => [
            <Link
              open={open}
              to={"asset:" + a.id}
              title={a.name}
            />,
            dep(a),
            topics
              .filter((r) => associatedAssets(props, r.id).has(a.id))
              .map((r) => r.name)
              .join("、") || "—",
            fmt(m.success),
            fmt(m.deliveries),
            pct(m.rating),
          ])}
        />
      </Panel>
    </>
  );
}
