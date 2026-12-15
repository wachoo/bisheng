import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { EmptyStateIllustration, Select, StateView } from "@bisheng/ui";
import { Outlined } from "bisheng-icons";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router-dom";
import { useSelectLabels } from "@/components/bs-comp/formFields/useSelectLabels";
import { isExecutionApplicable, type BoardAsset } from "@/controllers/API/companyBoards";
import { currentBoardMonth, resolveBoardMonth } from "../boardPeriod";
import { associatedAssets, fmt, pct, replyApprovalRate, useEmployeeUsage } from "./ActivityData";
import { bubbleColor, bubblePositions } from "./employeeCloud";
import { TrendNotice, useText } from "./ActivityWidgets";
import type { PrototypeViewProps } from "./types";

const ratingBands = [
  { rating: 1, label: "100%" },
  { rating: 0.8, label: "80% – <100%" },
  { rating: 0, label: "<80%" },
  { rating: null, label: "—" },
];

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
  const employees = useMemo(() => {
    const members = topic === "all" ? null : associatedAssets(view, topic);
    return view.data.assets.filter(
      (r) => r.kind === "employee" && isExecutionApplicable(r) && (!members || members.has(r.id)),
    );
  }, [view, topic]);
  const query = useEmployeeUsage(scope, employees.length > 0);
  const data = useMemo(() => {
    const usage = new Map(query.data?.map((row) => [row.asset_id, row]));
    return employees.flatMap((asset) => {
      const row = usage.get(asset.id);
      if (!row || row.successful <= 0) return [];
      return [{ asset, metrics: { success: row.successful, rating: replyApprovalRate(row.eligible_replies, row.rated_negative) } }];
    }).sort((a, b) => b.metrics.success - a.metrics.success || a.asset.id.localeCompare(b.asset.id));
  }, [employees, query.data]);
  const dots = useMemo(() => bubblePositions(data.map((r) => r.metrics.success), size.width, size.height), [data, size]);
  const activeIndex = data.findIndex((r) => r.asset.id === hover);
  const active = data[activeIndex];
  const activeDot = dots[activeIndex];
  const visibleY = (activeDot?.y ?? 0) - scrollTop;
  const name = (asset: BoardAsset) =>
    topics
      .filter((r) => associatedAssets(view, r.id).has(asset.id))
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
        <div className="al-bubble-filters" aria-label={t("cloudTopic")}>
          {[{ id: "all", name: t("cloudAllTopics") }, ...topics].map((r) => (
            <button
              key={r.id}
              data-bubble-topic={r.id}
              aria-pressed={topic === r.id}
              onClick={() => {
                setTopic(r.id);
                setHover(null);
                if (box.current) box.current.scrollTop = 0;
              }}
            >
              {r.name}
            </button>
          ))}
        </div>
        {query.isSuccess && <span className="al-caption">{data.length} {t("cloudEmployees")}</span>}
      </div>
      <div className="al-cloud-wrap">
        <div className="al-cloud" ref={box} onScroll={event => setScrollTop(event.currentTarget.scrollTop)}
          data-ready="true" role="group" aria-label={t("cloudLabel")} aria-busy={query.isFetching}>
          {employees.length > 0 && query.isError ? <TrendNotice retry={query.refetch} /> : !data.length && (
            <StateView
              size="panel"
              className="lv-cloud-empty"
              image={query.isFetching ? undefined : <EmptyStateIllustration />}
              title={t(!employees.length ? "cloudEmptyScope" : query.isLoading ? "cloudLoading" : "cloudEmpty")}
            />
          )}
          {dots.map((p, i) => {
            const { asset, metrics } = data[i];
            const title = [asset.name, fmt(metrics.success) + " " + t("cloudUses"), t("cloudRate") + " " + pct(metrics.rating)].join(" · ");
            const fullLabel = p.r >= 27;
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
                    "--bubble-color": bubbleColor(metrics.rating),
                    "--bubble-font": Math.min(17, Math.max(12, p.r * 0.22)) + "px",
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
                  <span className="al-bubble-name">{fullLabel ? asset.name : Array.from(asset.name).slice(0, p.r >= 17 ? 2 : 1).join("")}</span>
                )}
                {p.r >= 36 && <span className="lv-bubble-count">{fmt(metrics.success)} {t("cloudUses")}</span>}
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
              {name(active.asset)} · {fmt(active.metrics.success)} {t("cloudUses")} · {t("cloudRate")}{" "}
              {pct(active.metrics.rating)}
            </span>
          </div>
        )}
      </div>
      <div className="al-cloud-legend">
        <div className="lv-cloud-key">
          <span>{t("cloudSize")}</span>
          <span>{t("cloudRate")}</span>
          {ratingBands.map(({ rating, label }) => (rating !== null || data.some(row => row.metrics.rating === null)) && (
            <span key={label}>
              <i className="al-dot" style={{ background: bubbleColor(rating) }} />
              {rating === null ? t("cloudNoRating") : label}
            </span>
          ))}
        </div>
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
