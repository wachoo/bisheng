import { HealthProvider } from "./BoardHealth";
import { useQuery } from "@tanstack/react-query";
import { Segmented } from "@bisheng/ui";
import { Outlined } from "bisheng-icons";
import { useCallback, useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useTranslation } from "react-i18next";
import {
  Navigate,
  useLocation,
  useNavigate,
  useSearchParams,
} from "react-router-dom";
import { userContext } from "@/contexts/userContext";
import {
  getBoardAccess,
  type BoardAccess, type CompanyBoard,
} from "@/controllers/API/companyBoards";
import { getBoardRegisters } from "@/controllers/API/companyRegisters";
import { BoardLayerContext } from "./BoardLayerContext";
import { EmployeeConstruction } from "./prototype/EmployeeConstruction";
import { DrilldownRangePicker } from "./DrilldownRangePicker";
import { beijingDate, detailRanges, legacyRange, serializeDrilldownRange, type DrilldownRange } from "./drilldownRange";
import { currentBoardMonth, formatBoardMonth, resolveBoardMonth } from "./boardPeriod";
import Activity, { ActivityDetail } from "./prototype/Activity";
import { useBoardOverview } from "./prototype/ActivityData";
import { TOTAL_ASSET_DIRECTORY } from "./prototype/ActivityDirectory";
import Impact, { ImpactDetail } from "./prototype/Impact";
import { ProductionDetail } from "./prototype/ProductionDetail";
import Monitor from "./prototype/Monitor";
import { MonitorDetail } from "./prototype/MonitorDetail";
import Strategy, { StrategyDetail } from "./prototype/Strategy";
import { SubjectDetail } from "./prototype/SubjectDetail";
import type {
  PrototypeDetailProps,
  PrototypeViewProps,
} from "./prototype/types";
import "./prototype/prototype.css";
import "./prototype/shell.css";
import "./prototype/analytics.css";

const leadViews = [
  { view: "strategy", anchor: "strategy", icon: Outlined.Dashboard },
  { view: "impact", anchor: "business", icon: Outlined.BlocksAndArrows },
  { view: "activity", anchor: "adoption", icon: Outlined.Application },
] as const;

interface LeadViewMenuProps {
  view: string;
  onChange: (view: string) => void;
}

function LeadViewMenu({ view, onChange }: LeadViewMenuProps) {
  const { t } = useTranslation("companyBoards");
  const [header, setHeader] = useState<HTMLElement | null>(null);
  useLayoutEffect(() => {
    setHeader(document.getElementById("leadboard-header-menu"));
  }, []);
  return header && createPortal(
    <Segmented
      size="large"
      className="rounded-full [&>span[aria-hidden]]:rounded-full"
      aria-label={t("leadTitle")}
      value={view}
      onChange={onChange}
      options={leadViews.map(({ view, icon: Icon }) => ({
        value: view, label: t(view), icon: <Icon aria-hidden="true" />,
      }))}
    />,
    header,
  );
}

type Step = { target: string; title: string };
function getSteps(params: URLSearchParams, defaultTitle: string, directoryTitle: string): Step[] {
  const targets = params.getAll("detail");
  const labels = params.getAll("title");
  return targets
    .filter(Boolean)
    .map((target, i) => {
      if (target === "strategy:assets:all" || target === TOTAL_ASSET_DIRECTORY + ":all")
        target = TOTAL_ASSET_DIRECTORY;
      if (target === "strategy:highvalue") return { target, title: defaultTitle };
      return { target, title: target === TOTAL_ASSET_DIRECTORY ? directoryTitle : labels[i] || defaultTitle };
    });
}
function Detail(props: PrototypeDetailProps) {
  const { t } = useTranslation("companyBoards");
  const key = props.target.split(":")[0];
  if (props.board === "monitor" && props.target !== "strategy:assets:skill" && !["asset","department","topic-operations","monitor","feedback-queue","operations-register","topic-scenes"].includes(key))
    return <p className="al-empty">{t("navigation.leadDetail")}</p>;
  if (key === "asset" || key === "department")
    return <SubjectDetail {...props} />;
  if (key === "strategy") return <StrategyDetail {...props} />;
  if (
    [
      "monitor",
      "topic-operations",
      "operations-register",
      "feedback-queue",
    ].includes(key)
  )
    return <MonitorDetail {...props} />;
  if (
    [
      "applications",
      "ratings",
      "topic-register",
      "topic-scenes",
    ].includes(key)
  )
    return <ImpactDetail {...props} />;
  if (
    [
      "asset-usage",
      "usage-data",
      "tokens",
      "departments",
      "usage-ledger",
      "app-ranking",
      "worker-ranking",
      "activity-catalog",
      "activity-new",
    ].includes(key)
  )
    return <ActivityDetail {...props} />;
  return <p className="al-empty">{t("navigation.unknownDetail")}</p>;
}
type BoardLayerProps = {
  board: CompanyBoard;
  access: BoardAccess;
  period: string;
  view: "strategy" | "impact" | "activity" | "monitor";
  open: PrototypeViewProps["open"];
  changePeriod: (period: string) => void;
  step?: Step;
  onReady: () => void;
};

function BoardLayer({ board, access, period, view, step, open, changePeriod, onReady }: BoardLayerProps) {
  const { t, i18n } = useTranslation(["companyBoards", "boardPlans"]);
  const { active, range } = useContext(BoardLayerContext);
  const { user } = useContext(userContext);
  const [params, setParams] = useSearchParams();
  const [year, month] = period.split("-").map(Number);
  const overview = useBoardOverview(board, year, month, active);
  const rows = useQuery({
    queryKey: ["company-boards", "registers", user?.user_id, user?.tenant_id, board, year, month, range],
    queryFn: () => getBoardRegisters(board, year, month, range),
    enabled: active,
    keepPreviousData: true,
  });
  useLayoutEffect(() => {
    if (active && overview.data && rows.data) onReady();
  }, [active, overview.data, rows.data, onReady]);
  const failed = [overview, rows].find(query => query.isError);
  if (failed) return <p role="alert" className="al-empty">{t("loadFailed")}{" "}
    <button className="al-link" onClick={() => void failed.refetch()}>{t("retry")}</button></p>;
  if (!overview.data || !rows.data) return <p role="status" className="al-empty">{t("loading")}</p>;
  const department = board === "monitor" && params.get("om-department");
  if (department && !overview.data.departments.some(d => String(d.id) === department))
    return <p role="status" className="al-empty">{t("boardPlans:departmentUnavailable")}{" "}
      <button className="al-link" onClick={() => {
        const next = new URLSearchParams(params);
        next.delete("om-department");
        next.delete("om-page");
        setParams(next, { replace: true });
      }}>{t("allDepartments")}</button></p>;
  const props = { board, data: overview.data, registers: rows.data, access, period, changePeriod, open };
  const Home = { strategy: Strategy, activity: Activity, impact: Impact, monitor: Monitor }[view];
  const fresh = !overview.isPreviousData && !rows.isPreviousData;
  return <div hidden={!fresh} className={step ? undefined : "contents"}>
    <BoardLayerContext.Provider value={{ active: active && fresh, range }}>
    {step ? <Detail {...props} {...step} range={range!} /> : <>
      {board === "lead" && period !== currentBoardMonth() &&
        <time className="lv-board-period" dateTime={period}>{formatBoardMonth(period, i18n.resolvedLanguage)}</time>}
      <Home {...props} />
    </>}
    </BoardLayerContext.Provider>
  </div>;
}

export function CompanyBoardPage({ board }: { board: CompanyBoard }) {
  const { t } = useTranslation(["companyBoards", "boardPlans", "activityCharts"]);
  const { user } = useContext(userContext);
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const location = useLocation();
  const today = beijingDate();
  const period = resolveBoardMonth(params.get("period"), today.slice(0, 7));
  const current = board === "monitor" ? { view: "monitor", anchor: "operations" } as const
    : leadViews.find(v => v.view === params.get("view")) ?? leadViews[0];
  const access = useQuery({
    queryKey: ["company-boards", "access", user?.user_id, user?.tenant_id],
    queryFn: getBoardAccess,
  });
  const directoryTitle = t("activityCharts:assetDirectoryTitle");
  const steps = getSteps(params, t("navigation.detail"), directoryTitle);
  const ranges = detailRanges(params, today);
  const active = steps.at(-1);
  const targets = steps.map(s => s.target);
  const key = [board, current.view, period, ...targets].join("|");
  const viewport = useRef<HTMLDivElement>(null);
  const positions = useRef(new Map<string, number>());
  const parents = useRef(new Map<string, { idx: number; search: string; focus: Element | null }>());
  const focus = useRef<Element | null>(null);
  const restore = useCallback(() => {
    if (viewport.current) viewport.current.scrollTop = positions.current.get(key) ?? 0;
    if (focus.current instanceof HTMLElement && focus.current.isConnected) {
      focus.current.focus({ preventScroll: true });
      focus.current = null;
    }
  }, [key]);
  useLayoutEffect(restore, [restore]);
  useEffect(() => {
    const old = params.getAll("detailRange");
    const values = ranges.map(serializeDrilldownRange);
    if (old.length === values.length && old.every((v, i) => v === values[i])) return;
    const next = new URLSearchParams(params);
    next.delete("detailRange");
    values.forEach(value => next.append("detailRange", value));
    setParams(next, { replace: true, state: location.state });
  }, [params, ranges, setParams, location.state]);
  function saveScroll() {
    positions.current.set(key, viewport.current?.scrollTop ?? 0);
  }
  function routeParams(depth: number) {
    const next = new URLSearchParams(params);
    for (const name of ["detail", "title", "detailRange"]) next.delete(name);
    steps.slice(0, depth).forEach((s, i) => {
      next.append("detail", s.target);
      next.append("title", s.title);
      next.append("detailRange", serializeDrilldownRange(ranges[i]));
    });
    return next;
  }
  function open(target: string, title: string, selected?: DrilldownRange) {
    saveScroll();
    const next = routeParams(steps.length);
    const kind = target.split(/[?:]/)[0];
    if (kind === "topic-operations" || target.startsWith("monitor:ledger:")) {
      for (const name of ["om-page", "om-ledger-entry", "om-ledger-health"]) next.delete(name);
      if (kind === "topic-operations") {
        for (const name of ["om-topic", "om-scene", "om-kind", "om-department"]) next.delete(name);
      }
    }
    next.delete(kind + "-range");
    next.delete(kind + "-page");
    const inherit = /^monitor:(run|issue):/.test(target) ||
      (steps.at(-1)?.target === "strategy:assets:skill" && target.startsWith("asset:skill:"));
    const range = selected || (inherit && ranges.at(-1)) || legacyRange(target, new URLSearchParams({ period }), today);
    next.append("detail", target);
    next.append("title", target === TOTAL_ASSET_DIRECTORY ? directoryTitle : title);
    next.append("detailRange", serializeDrilldownRange(range));
    const parent = { idx: window.history.state?.idx ?? 0, search: location.search };
    const childKey = key + "|" + target;
    parents.current.set(childKey, { ...parent, focus: document.activeElement });
    setParams(next, { state: { boardParent: { ...parent, childKey } } });
  }
  function back() {
    const saved = location.state?.boardParent;
    const parent = parents.current.get(key) || (saved?.childKey === key ? { ...saved, focus: null } : undefined);
    if (parent) {
      focus.current = parent.focus;
      const distance = (window.history.state?.idx ?? 0) - parent.idx;
      if (distance > 0) navigate(-distance);
      else navigate({ pathname: location.pathname, search: parent.search }, { replace: true });
      return;
    }
    const next = routeParams(steps.length - 1);
    if (steps.length === 1 && board === "lead") next.delete("period");
    setParams(next, { replace: true });
  }
  function changeRange(value: DrilldownRange) {
    let depth = steps.length;
    while (depth > 0 && /^monitor:(run|issue):/.test(steps[depth - 1].target)) depth--;
    const next = routeParams(Math.max(0, depth - 1));
    const parent = steps[depth - 1];
    const issue = active?.target.startsWith("monitor:issue:");
    next.append("detail", parent?.target || (issue ? "monitor:feedback:pending" : "monitor:ledger:all"));
    next.append("title", parent?.title || t(issue ? "navigation.pendingFeedback" : "range.operationalLedger"));
    next.append("detailRange", serializeDrilldownRange(value));
    const kind = parent?.target.split(":")[0];
    if (kind === "labor" || kind === "deliveries") next.delete(kind + "-page");
    if (board === "monitor" || kind === "topic-operations" || kind === "operations-register") next.delete("om-page");
    setParams(next, { replace: true, state: location.state });
  }
  function changePeriod(value: string) {
    if (resolveBoardMonth(value, today.slice(0, 7)) !== value) return;
    const next = new URLSearchParams(params);
    next.set("period", value);
    setParams(next, { replace: true });
  }
  if (params.get("view") === "register" && access.data?.manage)
    return <Navigate replace to={"/board-ledger?year=" + period.slice(0, 4)} />;
  if (params.get("view") === "feedback" && !active && access.data?.resolve)
    return <Navigate replace to={"/monitorboard?view=monitor&period=" + period +
      "&detail=monitor:feedback:pending&detailRange=all&title=" + encodeURIComponent(t("navigation.pendingFeedback"))} />;
  const layer = { board, view: current.view, period, open, changePeriod, onReady: restore };
  return <div ref={viewport} className="company-board-screen" onScroll={saveScroll}>
    <div id="ai-leader" data-active-screen={current.anchor} data-overview={String(!active)}>
      {board === "lead" && access.data?.lead &&
        <LeadViewMenu view={current.view} onChange={view => setParams({ view })} />}
      <main className="al-main">
        {access.isError ? <p role="alert" className="al-empty">{t("loadFailed")}{" "}
          <button className="al-link" onClick={() => void access.refetch()}>{t("retry")}</button></p>
          : !access.data?.[board] ? <p role="status" className="al-empty">{t(access.data ? "denied" : "loading")}</p>
          : <HealthProvider board={board}>
            <div id="al-home" hidden={!!active}>
              <BoardLayerContext.Provider value={{ active: !active }}>
                <BoardLayer key={[user?.user_id, user?.tenant_id, board, current.view, period].join("/")}
                  {...layer} access={access.data} />
              </BoardLayerContext.Provider>
            </div>
            <section id="al-detail" hidden={!active} aria-live="polite">
              {steps.map((step, i) => {
                const production = board === "lead" && /^(labor|deliveries)([?:]|$)/.test(step.target);
                const construction = board === "lead" && /^strategy:(annual|month)(:|$)/.test(step.target);
                const selected = i === steps.length - 1;
                const range = ranges[i];
                return <div key={[user?.user_id, user?.tenant_id, board, current.view, ...targets.slice(0, i + 1)].join("|")} hidden={!selected}>
                  <BoardLayerContext.Provider value={{ active: selected, range: serializeDrilldownRange(range) }}>
                    <button type="button" className="al-link al-detail-back" data-back onClick={back}>
                      ← {t(i ? "navigation.backOne" : "navigation.backHome")}
                    </button>
                    <div className="al-detail-title">
                      <h1>{production ? t(step.target.startsWith("labor") ? "activityCharts:productionWorkHours" : "activityCharts:productionOutputDetail")
                        : step.target.startsWith("strategy:month:") ? t("range.employeeRegister") : step.title}</h1>
                      <DrilldownRangePicker range={range} custom={production} onChange={changeRange} />
                    </div>
                    {production ? <ProductionDetail target={step.target} range={range} open={open} />
                      : construction ? <EmployeeConstruction range={serializeDrilldownRange(range)} open={open} />
                      : <BoardLayer {...layer} step={step} access={access.data!} />}
                  </BoardLayerContext.Provider>
                </div>;
              })}
            </section>
          </HealthProvider>}
      </main>
    </div>
  </div>;
}
