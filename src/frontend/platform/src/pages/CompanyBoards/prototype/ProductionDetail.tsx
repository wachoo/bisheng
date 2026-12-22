import { BoardLayerContext } from "../BoardLayerContext";
import { toProductionDates, type DrilldownRange } from "../drilldownRange";
import { useQuery } from "@tanstack/react-query";
import { useContext, useEffect } from "react";
import { useTranslation } from "react-i18next";
import { useLocation, useSearchParams } from "react-router-dom";
import { userContext } from "@/contexts/userContext";
import { getDeliverables, getWorkHours, type DeliverySource, type ProductionRange } from "@/controllers/API/companyProduction";
import { aggregation, EFFICIENCY_YUAN_PER_PERSON_DAY, fmt, formatLaborEfficiency, HOURS_PER_PERSON_DAY, personDaysForHours, tokenDisplay, useDetailTrends } from "./ActivityData";
import { Chart, Metric, Panel, Table, useText, type OpenTarget } from "./ActivityWidgets";
import { countDeliveryTypes, deliveryTypeLabels } from "./deliveryTypes";
import "./productionDetail.css";

const pageSize = 20;
const deliverySourceLabels = new Map<DeliverySource, string>([
  ["assistant", "delivery.source_assistant"],
  ["workbench", "delivery.source_workbench"],
  ["workflow", "delivery.source_workflow"],
]);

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
  const { active } = useContext(BoardLayerContext);
  const params = { ...range, page, page_size: pageSize };
  const query = useQuery({
    queryKey: ["company-boards", "work-hours", user?.tenant_id, user?.user_id, params],
    queryFn: () => getWorkHours(params),
    enabled: active,
  });
  useCorrectPage(active ? query.data?.total : undefined, page, setPage);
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
        to="deliveries:all" detailTitle={t("productionOutputDetail")} open={open} />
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

function DeliveryTrend() {
  const t = useText();
  const { t: boardText } = useTranslation("companyBoards");
  const query = useDetailTrends("lead");
  const buckets = query.data?.buckets;
  const values = buckets?.map(row => aggregation(row));
  return <Panel title={t("productionOutputTrend")}>
    {query.isError ? <QueryNotice retry={query.refetch} /> : !values || !buckets ? <QueryNotice /> :
      <Chart name={t("productionOutputs")} unit={t("productionPieces")} selected={0}
        labels={buckets.map(row => row.key)} values={values.map(row => row.deliveries)}
        line={{ name: t("productionTokens"), unit: tokenDisplay(aggregation(query.data?.total).tokens, t), values: values.map(row => row.tokens) }} />}
    {!!query.data?.undated_deliverables &&
      <p className="al-caption">{boardText("range.undated")} · {fmt(query.data.undated_deliverables)} {t("productionPieces")}</p>}
  </Panel>;
}

function Deliveries({ range, page, setPage }: PageProps) {
  const { t } = useTranslation("activityCharts");
  const { user } = useContext(userContext);
  const dateTime = useDateTime();
  const { active } = useContext(BoardLayerContext);
  const params = { ...range, page, page_size: pageSize };
  const query = useQuery({
    queryKey: ["company-boards", "deliverables", user?.tenant_id, user?.user_id, params],
    queryFn: () => getDeliverables(params),
    enabled: active,
  });
  useCorrectPage(active ? query.data?.total : undefined, page, setPage);
  if (query.isError) return <QueryNotice retry={query.refetch} />;
  const data = query.data;
  if (!data) return <QueryNotice />;
  const counts = countDeliveryTypes(data.categories);
  const totalLabel = !data.files_known && data.deliverables !== null ? "delivery.confirmed" : "productionTotal";
  return <>
    <Panel title={t("productionOutputTypes")} action={<strong>{t(totalLabel)} {fmt(data.deliverables)} {t("productionPieces")}</strong>}>
      {!data.files_known && <p className="al-info">{t("delivery.partial_outputs")}</p>}
      <Table heads={[t("productionOutputCategory"), t("productionItemCount")]}
        rows={Array.from(deliveryTypeLabels)
          .filter(([category]) => (counts.get(category) ?? 0) > 0)
          .map(([category, label]) => [t(label), fmt(counts.get(category))])} />
    </Panel>
    <Panel title={t("productionDeliveryRows")} className="production-records">
      <Table heads={[t("delivery.output_time"), t("productionEmployee"), t("delivery.source"), t("productionOutputForm"), t("productionOutputCategory")]}
        rows={data.data.map(row => {
          const time = row.occurred_at ? Date.parse(row.occurred_at) : NaN;
          const category = t(deliveryTypeLabels.get(row.category) ?? "delivery.unknown_type");
          const format = row.kind === "file" ? row.format?.toUpperCase() : undefined;
          const type = format && format !== category.toUpperCase() ? `${category} · ${format}` : category;
          return [
            Number.isFinite(time) ? dateTime.format(time) : t("delivery.unknown"),
            row.employee_name || "—",
            t((row.source && deliverySourceLabels.get(row.source)) || "delivery.unknown"),
            t(row.kind === "file" ? "productionFile" : "productionVersion"),
            type,
          ];
        })} pageSize={pageSize} pagination={{ total: data.total, page, setPage }} />
    </Panel>
    <DeliveryTrend />
  </>;
}

interface ProductionDetailProps {
  target: string;
  range: DrilldownRange;
  open: (target: string, title: string, range?: DrilldownRange) => void;
}
export function ProductionDetail({ target, range, open }: ProductionDetailProps) {
  const kind = target.split(/[?:]/)[0];
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const pageValue = Number(params.get(kind + "-page"));
  const page = Number.isSafeInteger(pageValue) && pageValue > 0 ? pageValue : 1;
  function changePage(value: number) {
    const next = new URLSearchParams(params);
    if (value === 1) next.delete(kind + "-page");
    else next.set(kind + "-page", String(value));
    setParams(next, { replace: true, state: location.state });
  }
  const pageProps = { range: toProductionDates(range), page, setPage: changePage };
  return <div className="production-detail">
    {kind === "labor" ? <WorkHours {...pageProps} open={(target, title) => open(target, title, range)} /> : <Deliveries {...pageProps} />}
  </div>;
}
