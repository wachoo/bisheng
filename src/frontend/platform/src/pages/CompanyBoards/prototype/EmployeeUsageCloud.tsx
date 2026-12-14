import { useEffect, useRef, useState, type CSSProperties } from "react";
import { EmptyStateIllustration, Select, StateView } from "@bisheng/ui";
import { Outlined } from "bisheng-icons";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import { useSelectLabels } from "@/components/bs-comp/formFields/useSelectLabels";
import { isExecutionApplicable, type BoardAsset } from "@/controllers/API/companyBoards";
import { currentBoardMonth, resolveBoardMonth } from "../boardPeriod";
import { associatedAssets, fmt, pct, replyApprovalRate, topicColors, useEmployeeUsage } from "./ActivityData";
import { TrendNotice, useText } from "./ActivityWidgets";
import type { PrototypeViewProps } from "./types";

type Dot = { x: number; y: number; r: number };
/** Areas are normalized to the busiest visible employee, independent of the number of employees. */
function bubblePositions(values: number[], width: number, height: number): Dot[] {
  if (!values.length || width < 24 || height < 24) return [];
  const gap = 10;
  const maxRadius = Math.min(84, width * 0.36, height * 0.42);
  const maxUses = values[0]; // Callers order employees by descending usage.
  const rows: { dots: Dot[]; width: number; height: number }[] = [];
  let row = { dots: [] as Dot[], width: 0, height: 0 };
  for (const uses of values) {
    const r = Math.max(5, maxRadius * Math.sqrt(uses / maxUses));
    if (row.dots.length && row.width + gap + 2 * r > width - 2 * gap) {
      rows.push(row);
      row = { dots: [], width: 0, height: 0 };
    }
    const left = row.width + (row.dots.length ? gap : 0);
    row.dots.push({ x: left + r, y: 0, r });
    row.width = left + r * 2;
    row.height = Math.max(row.height, 2 * r);
  }
  rows.push(row);
  const usedHeight = rows.reduce((sum, line) => sum + line.height + gap, -gap);
  let top = Math.max(gap, (height - usedHeight) / 2);
  return rows.flatMap(line => {
    const left = (width - line.width) / 2;
    const dots = line.dots.map(dot => ({ ...dot, x: left + dot.x, y: top + line.height / 2 }));
    top += line.height + gap;
    return dots;
  });
}

export function EmployeeUsageCloud({ view }: { view: PrototypeViewProps }) {
  const t = useText();
  const { i18n } = useTranslation();
  const labels = useSelectLabels();
  const [params, setParams] = useSearchParams();
  const today = currentBoardMonth();
  const [year, monthNumber] = today.split("-");
  const months = Array.from({ length: Number(monthNumber) }, (_, index) =>
    year + "-" + String(Number(monthNumber) - index).padStart(2, "0"));
  const savedScope = params.get("employee-usage-scope");
  const activeMonth = savedScope && resolveBoardMonth(savedScope, today) === savedScope ? savedScope : null;
  const scope = activeMonth ?? (savedScope === "year" ? "year" : "all");
  const [lastMonth, setLastMonth] = useState(today);
  const [monthMenuOpen, setMonthMenuOpen] = useState(false);
  const month = activeMonth ?? (months.includes(lastMonth) ? lastMonth : today);
  const monthFormat = new Intl.DateTimeFormat(i18n.resolvedLanguage, { month: "short", timeZone: "UTC" });
  const labelForMonth = (value: string) => monthFormat.format(new Date(value + "-01T00:00:00Z"));
  const historicalMonthLabel = months.includes(month) ? undefined : new Intl.DateTimeFormat(i18n.resolvedLanguage, {
    year: "numeric", month: "long", timeZone: "UTC",
  }).format(new Date(month + "-01T00:00:00Z"));
  const [topic, setTopic] = useState("all"),
    [hover, setHover] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const [scrollTop, setScrollTop] = useState(0);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ob = new ResizeObserver(() => setSize({ width: el.clientWidth, height: el.clientHeight }));
    ob.observe(el);
    return () => ob.disconnect();
  }, []);
  const topics = view.data.ledger.filter((r) => r.kind === "topic");
  const associations = new Map(topics.map((r) => [r.id, associatedAssets(view, r.id)]));
  const employees = view.data.assets.filter(
    (r) => r.kind === "employee" && isExecutionApplicable(r) && (topic === "all" || associations.get(topic)?.has(r.id)),
  );
  const query = useEmployeeUsage(scope, employees.length > 0);
  const usage = new Map(query.data?.map((row) => [row.asset_id, row]));
  const data = employees.flatMap((asset) => {
    const row = usage.get(asset.id);
    if (!row?.successful) return [];
    return [{ asset, metrics: { success: row.successful, rating: replyApprovalRate(row.eligible_replies, row.rated_negative) } }];
  }).sort((a, b) => b.metrics.success - a.metrics.success || a.asset.id.localeCompare(b.asset.id));
  const dots = bubblePositions(
    data.map((r) => r.metrics.success),
    size.width,
    size.height,
  );
  const activeIndex = data.findIndex((r) => r.asset.id === hover);
  const active = data[activeIndex];
  const activeDot = dots[activeIndex];
  const visibleY = (activeDot?.y ?? 0) - scrollTop;
  const name = (asset: BoardAsset) =>
    topics
      .filter((r) => associations.get(r.id)?.has(asset.id))
      .map((r) => r.name)
      .join("、") || "—";
  function changeScope(nextScope: string) {
    setMonthMenuOpen(false);
    if (savedScope === (nextScope === "all" ? null : nextScope)) return;
    setLastMonth(month);
    const next = new URLSearchParams(params);
    if (nextScope === "all") next.delete("employee-usage-scope");
    else next.set("employee-usage-scope", nextScope);
    setParams(next, { replace: true, preventScrollReset: true });
    setHover(null);
    if (box.current) box.current.scrollTop = 0;
    setScrollTop(0);
  }

  return (
    <>
      <div className="al-cloud-toolbar">
        <div className="al-bubble-filters" aria-label={t("专题")}>
          {[{ id: "all", name: t("全部") }, ...topics].map((r, i) => (
            <button
              key={r.id}
              data-bubble-topic={r.id}
              aria-pressed={topic === r.id}
              onClick={() => setTopic(r.id)}
            >
              {i > 0 && <i className="al-dot" style={{ background: topicColors[(i - 1) % 4] }} />}
              {r.name}
            </button>
          ))}
        </div>
        {query.isSuccess && <span className="al-caption">{data.length} {t("名数字员工")}</span>}
      </div>
      <div className="al-cloud-wrap">
        <div className="al-cloud" ref={box} onScroll={event => setScrollTop(event.currentTarget.scrollTop)}
          data-ready="true" role="group" aria-label={t("数字员工使用气泡云")} aria-busy={query.isFetching}>
          {employees.length > 0 && query.isError ? <TrendNotice retry={query.refetch} /> : !data.length && (
            <StateView
              size="panel"
              className="lv-cloud-empty"
              image={query.isFetching ? undefined : <EmptyStateIllustration />}
              title={t(!employees.length ? "当前范围没有数字员工" : query.isLoading ? "cloudLoading" : "cloudEmpty")}
            />
          )}
          {dots.map((p, i) => {
            const { asset, metrics } = data[i];
            const color = topics.findIndex((topic) => associations.get(topic.id)?.has(asset.id));
            const title = asset.name + " · " + fmt(metrics.success) + " " + t("次");
            const fullLabel = p.r >= 38;
            return (
              <button
                key={asset.id}
                className="al-bubble"
                data-app={asset.id}
                data-uses={metrics.success}
                data-full-label={fullLabel || undefined}
                style={
                  {
                    left: p.x,
                    top: p.y,
                    width: p.r * 2,
                    height: p.r * 2,
                    "--bubble-color": topicColors[Math.max(0, color) % 4],
                    "--bubble-font": (fullLabel ? Math.min(17, p.r * 0.25) : Math.max(10, Math.min(25, p.r * 0.72))) + "px",
                  } as CSSProperties
                }
                aria-label={title}
                onMouseEnter={() => setHover(asset.id)}
                onFocus={() => setHover(asset.id)}
                onMouseLeave={() => setHover(null)}
                onBlur={() => setHover(null)}
                onClick={() => view.open("asset:" + asset.id, asset.name)}
              >
                {p.r >= 9 && (
                  <span className="al-bubble-name">{fullLabel ? asset.name : Array.from(asset.name)[0]}</span>
                )}
                {fullLabel && p.r >= 46 && <span className="lv-bubble-count">{fmt(metrics.success)} {t("次")}</span>}
              </button>
            );
          })}
        </div>
        {active && activeDot && (
          <div className="al-bubble-tooltip" role="status" style={{
            left: Math.max(4, Math.min(size.width - 216, activeDot.x - 104)),
            top: visibleY + activeDot.r + 78 <= size.height
              ? visibleY + activeDot.r + 4
              : Math.max(4, visibleY - activeDot.r - 70),
          }}>
            <b>{active.asset.name}</b>
            <span>
              {name(active.asset)} · {fmt(active.metrics.success)} {t("次")} · {t("好评率")}{" "}
              {pct(active.metrics.rating)}
            </span>
          </div>
        )}
      </div>
      <div className="al-cloud-legend">
        <span>{t("气泡大小 · 使用次数")}</span>
        <div className="lv-cloud-scope" role="group" aria-label={t("cloudScope")}>
          <button type="button" aria-pressed={scope === "all"} onClick={() => changeScope("all")}>
            {t("cloudAllTime")}
          </button>
          <button type="button" aria-pressed={scope === "year"} onClick={() => changeScope("year")}>
            {t("cloudThisYear")}
          </button>
          <Select
            {...labels}
            aria-label={t("cloudMonths") + " " + (historicalMonthLabel ?? labelForMonth(month))}
            open={activeMonth !== null && monthMenuOpen}
            value={historicalMonthLabel ? null : month}
            options={months.map((value) => ({ value, label: labelForMonth(value) }))}
            onOpenChange={(open) => {
              if (open && !activeMonth) changeScope(month);
              else setMonthMenuOpen(open);
            }}
            onChange={(value) => {
              if (typeof value === "string") changeScope(value);
            }}
            trigger={
              <button type="button" aria-current={activeMonth ? true : undefined} title={historicalMonthLabel}>
                {labelForMonth(month)} <Outlined.Down aria-hidden />
              </button>
            }
          />
        </div>
      </div>
    </>
  );
}
