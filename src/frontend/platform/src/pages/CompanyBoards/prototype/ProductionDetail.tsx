import { useQuery } from "@tanstack/react-query";
import { useContext, useEffect } from "react";
import { useTranslation } from "react-i18next";
import { useLocation, useSearchParams } from "react-router-dom";
import { userContext } from "@/contexts/userContext";
import { getDeliverables, getWorkHours, type ProductionRange } from "@/controllers/API/companyProduction";
import { aggregation, EFFICIENCY_YUAN_PER_PERSON_DAY, fmt, formatLaborEfficiency, HOURS_PER_PERSON_DAY, personDaysForHours, useBoardTrends } from "./ActivityData";
import { Chart, Metric, Panel, Table, useText, type OpenTarget } from "./ActivityWidgets";
import { ProductionDateFilter } from "./ProductionDateFilter";
import "./productionDetail.css";

const pageSize = 20;
const outputTypes: Record<string, string> = { document: "productionDocument", image: "productionImage", page: "productionPage", other: "productionOther" };

function lastDay(month: string) {
  const [year, number] = month.split("-").map(Number);
  return new Date(Date.UTC(year, number, 0)).toISOString().slice(0, 10);
}
function beijingToday() {
  return new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
  }).format(new Date());
}
function rangeKey({ start_date, end_date }: ProductionRange) {
  return start_date && end_date ? [start_date, end_date].join("..") : "all";
}
function parseRange(selection: string): ProductionRange | undefined {
  if (selection === "all") return {};
  const [start, end] = selection.split("..");
  const isDate = (v?: string) => !!v && /^\d{4}-\d{2}-\d{2}$/.test(v)
    && Number.isFinite(Date.parse(v)) && new Date(v).toISOString().slice(0, 10) === v;
  if (isDate(start) && isDate(end) && start <= end) return { start_date: start, end_date: end };
}
function initialRange(kind: string, scope: string, period: string): ProductionRange {
  const explicit = parseRange(scope);
  if (explicit) return explicit;
  const year = period.slice(0, 4);
  const month = /^(?:[1-9]|1[0-2])$/.test(scope) ? year + "-" + scope.padStart(2, "0") : undefined;
  if (!month && !(kind === "deliveries" && scope === "year")) return {};
  const end = lastDay(month ?? period);
  const today = beijingToday();
  return { start_date: (month ?? year + "-01") + "-01", end_date: end < today ? end : today };
}
function duration(seconds: number | null, t: (key: string) => string) {
  if (seconds === null) return { value: "—", unit: "" };
  if (seconds < 60) return { value: fmt(seconds), unit: t("productionSeconds") };
  if (seconds < 3600) return { value: fmt(seconds / 60), unit: t("productionMinutes") };
  return { value: fmt(seconds / 3600), unit: t("productionHours") };
}

interface PageProps {
  range: ProductionRange;
  page: number;
  setPage: (page: number) => void;
}
function useCorrectPage(total: number | undefined, page: number, setPage: PageProps["setPage"]) {
  useEffect(() => {
    if (total === undefined) return;
    const last = Math.max(1, Math.ceil(total / pageSize));
    if (page > last) setPage(last);
  }, [total, page, setPage]);
}

function QueryNotice({ retry }: { retry?: () => unknown }) {
  const { t } = useTranslation("companyBoards");
  return retry ? <div role="alert" className="al-empty">
    {t("loadFailed")} <button className="al-link" onClick={() => void retry()}>{t("retry")}</button>
  </div> : <p role="status" className="al-empty">{t("loading")}</p>;
}

function useDateTime() {
  const { i18n } = useTranslation();
  return new Intl.DateTimeFormat(i18n.resolvedLanguage, {
    timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
  });
}
function WorkHours({ range, page, setPage, open }: PageProps & { open: OpenTarget }) {
  const t = useText();
  const { t: activityText, i18n } = useTranslation("activityCharts");
  const { user } = useContext(userContext);
  const dateTime = useDateTime();
  const params = { ...range, page, page_size: pageSize };
  const query = useQuery({
    queryKey: ["company-boards", "work-hours", user?.tenant_id, user?.user_id, params],
    queryFn: () => getWorkHours(params),
  });
  useCorrectPage(query.data?.total, page, setPage);
  if (query.isError) return <QueryNotice retry={query.refetch} />;
  const data = query.data;
  if (!data) return <QueryNotice />;
  const hours = data.active_seconds === null ? null : data.active_seconds / 3600;
  const personDays = personDaysForHours(hours);
  return <>
    <div className="al-stats production-metrics">
      <Metric name={t("laborTotalTime")} {...duration(data.active_seconds, t)} />
      <Metric name={t("laborPersonDays")} value={fmt(personDays, 4)} unit={personDays === null ? "" : t("productionPersonDays")} />
      <Metric
        name={t("laborEfficiency")}
        value={formatLaborEfficiency(personDays, i18n.resolvedLanguage)}
        unit={personDays === null ? "" : t("currencyYuan")}
        help={{
          label: t("laborEfficiencyHelp"),
          content: activityText("laborEfficiencyFormula", { hours: HOURS_PER_PERSON_DAY, yuan: EFFICIENCY_YUAN_PER_PERSON_DAY }),
        }}
      />
      <Metric name={t("productionConcurrentOutputs")} value={fmt(data.deliverables)} unit={t("productionPieces")}
        to={"deliveries:" + rangeKey(range)} detailTitle={t("productionOutputDetail")} open={open} />
    </div>
    <Panel title={t("laborExecutionRows")} className="production-records">
      <Table heads={[t("laborEndTime"), t("productionEmployee"), t("laborStatus"), t("laborDuration")]}
        rows={data.data.map(row => {
          const time = duration(row.active_seconds, t);
          return [
            dateTime.format(new Date(row.ended_at)), row.employee_name || "—",
            <span className="production-result" data-status={row.status}>{t(row.status === "success" ? "laborSucceeded" : "laborFailed")}</span>,
            [time.value, time.unit].filter(Boolean).join(" "),
          ];
        })} pageSize={pageSize} pagination={{ total: data.total, page, setPage }} />
    </Panel>
  </>;
}

function DeliveryTrend({ range }: { range: ProductionRange }) {
  const t = useText();
  const start = range.start_date, end = range.end_date;
  const year = Number(end?.slice(0, 4));
  const coversMonths = year >= 2000 && year <= 2100 && !!start && !!end && end <= beijingToday() && start.endsWith("-01") && start.slice(0, 4) === end.slice(0, 4)
    && (lastDay(end.slice(0, 7)) === end || end === beijingToday());
  const first = Number(start?.slice(5, 7)), last = Number(end?.slice(5, 7));
  const query = useBoardTrends({ year, month: last }, "lead", coversMonths);
  if (!coversMonths) return null;
  const months = query.data?.months.slice(first - 1, last).map(row => aggregation(row));
  return <Panel title={t("productionOutputTrend")}>
    {query.isError ? <QueryNotice retry={query.refetch} /> : !months ? <QueryNotice /> :
      <Chart name={t("productionOutputs")} unit={t("productionPieces")} selected={0} firstMonth={first}
        values={months.map(row => row.deliveries)}
        line={{ name: t("productionTokens"), unit: t("productionMillionTokens"), values: months.map(row => row.tokens === null ? null : row.tokens / 1e6) }} />}
  </Panel>;
}

function Deliveries({ range, page, setPage }: PageProps) {
  const t = useText();
  const { user } = useContext(userContext);
  const dateTime = useDateTime();
  const params = { ...range, page, page_size: pageSize };
  const query = useQuery({
    queryKey: ["company-boards", "deliverables", user?.tenant_id, user?.user_id, params],
    queryFn: () => getDeliverables(params),
  });
  useCorrectPage(query.data?.total, page, setPage);
  if (query.isError) return <QueryNotice retry={query.refetch} />;
  const data = query.data;
  if (!data) return <QueryNotice />;
  const typeLabel = (category: string | null) => t(outputTypes[category ?? ""] ?? "productionUncategorized");
  return <>
    <Panel title={t("productionOutputTypes")} action={<strong>{t("productionTotal")} {fmt(data.deliverables)} {t("productionPieces")}</strong>}>
      <Table heads={[t("productionOutputCategory"), t("productionItemCount")]}
        rows={[...Object.keys(outputTypes), null].map(category => [
          typeLabel(category), fmt(data.deliverables === null ? null : (data.categories.find(row => row.category === category)?.count ?? 0)),
        ])} />
    </Panel>
    <Panel title={t("productionDeliveryRows")} className="production-records">
      {!data.files_known && <p className="al-info">{t("productionPartialOutputs")}</p>}
      <Table heads={[t("productionOutputTime"), t("productionEmployee"), t("productionOutputForm"), t("productionOutputCategory")]}
        rows={data.data.map(row => [
          dateTime.format(new Date(row.occurred_at)), row.employee_name || "—",
          t(row.kind === "file" ? "productionFile" : "productionVersion"), typeLabel(row.category),
        ])} pageSize={pageSize} pagination={{ total: data.total, page, setPage }} />
    </Panel>
    <DeliveryTrend range={range} />
  </>;
}

export function ProductionDetail({ target, period, open }: { target: string; period: string; open: OpenTarget }) {
  const [kind, scope = "all"] = target.split(":");
  const t = useText();
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const requested = params.get(kind + "-range");
  const range = (requested && parseRange(requested)) || initialRange(kind, scope, period);
  const pageValue = Number(params.get(kind + "-page"));
  const page = Number.isSafeInteger(pageValue) && pageValue > 0 ? pageValue : 1;
  function changePage(value: number, dates?: ProductionRange) {
    const next = new URLSearchParams(params);
    if (dates) next.set(kind + "-range", rangeKey(dates));
    if (value === 1) next.delete(kind + "-page");
    else next.set(kind + "-page", String(value));
    setParams(next, { replace: true, state: location.state });
  }
  const pageProps = { range, page, setPage: changePage };
  return <div className="production-detail">
    <div className="al-detail-title">
      <h1>{t(kind === "labor" ? "productionWorkHours" : "productionOutputDetail")}</h1>
      <ProductionDateFilter range={range} onChange={value => changePage(1, value)} />
    </div>
    {kind === "labor" ? <WorkHours {...pageProps} open={open} /> : <Deliveries {...pageProps} />}
  </div>;
}
