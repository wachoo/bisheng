import type { ProductionRange } from "@/controllers/API/companyProduction";

// Matches the lower bound of both board and production API queries.
const earliestReportDate = "1000-01-02";

export type DrilldownRange =
  | { kind: "all" }
  | { kind: "year" }
  | { kind: "month"; month: string }
  | { kind: "dates"; start: string; end: string };

export function beijingDate(now = new Date()) {
  return new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
  }).format(now);
}

function validDate(value: string, today: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || value < earliestReportDate || value > today) return false;
  const epoch = Date.parse(value);
  return Number.isFinite(epoch) && new Date(epoch).toISOString().slice(0, 10) === value;
}

export function parseDrilldownRange(value: string | null, today = beijingDate()): DrilldownRange {
  if (value === "year") return { kind: "year" };
  if (value?.startsWith("month:")) {
    const month = value.slice(6);
    if (validDate(month + "-01", today)) return { kind: "month", month };
  }
  if (value?.startsWith("dates:")) {
    const [start, end, extra] = value.slice(6).split("..");
    if (extra === undefined && validDate(start, today) && validDate(end, today) && start <= end) {
      return { kind: "dates", start, end };
    }
  }
  return { kind: "all" };
}

export function serializeDrilldownRange(range: DrilldownRange) {
  if (range.kind === "month") return "month:" + range.month;
  if (range.kind === "dates") return "dates:" + range.start + ".." + range.end;
  return range.kind;
}

export function legacyRange(target: string, params: URLSearchParams, today: string): DrilldownRange {
  const [path, query] = target.split("?");
  const [kind, scope, arg] = path.split(":");
  const inner = new URLSearchParams(query);
  if (kind === "labor" || kind === "deliveries") {
    const start = inner.get("start_date") || params.get("start_date");
    const end = inner.get("end_date") || params.get("end_date");
    for (const value of [params.get(kind + "-range"), start && end ? start + ".." + end : null, scope]) {
      if (value === "all") return { kind: "all" };
      const dates = parseDrilldownRange("dates:" + value, today);
      if (dates.kind === "dates") return dates;
    }
  }
  const chartMonth = kind === "strategy" && scope === "month" ? arg
    : ["labor", "deliveries", "applications"].includes(kind) ? scope
    : (inner.get("window") || params.get("window")) === "month" ? inner.get("month") || params.get("month") : null;
  if (chartMonth && /^(?:0?[1-9]|1[0-2])$/.test(chartMonth)) {
    const base = parseDrilldownRange("month:" + params.get("period"), today);
    const year = (base.kind === "month" ? base.month : today).slice(0, 4);
    return parseDrilldownRange("month:" + year + "-" + chartMonth.padStart(2, "0"), today);
  }
  return { kind: "all" };
}

export function detailRanges(params: URLSearchParams, today = beijingDate()) {
  const ranges = params.getAll("detailRange");
  return params.getAll("detail").map((target, i) => ranges[i] === undefined
    ? legacyRange(target, params, today) : parseDrilldownRange(ranges[i], today));
}

export function toProductionDates(range: DrilldownRange, today = beijingDate()): ProductionRange {
  if (range.kind === "all") return {};
  if (range.kind === "dates") return { start_date: range.start, end_date: range.end };
  if (range.kind === "year") return { start_date: today.slice(0, 4) + "-01-01", end_date: today };
  const end = new Date(range.month + "-01T00:00:00Z");
  end.setUTCMonth(end.getUTCMonth() + 1, 0);
  const last = end.toISOString().slice(0, 10);
  return { start_date: range.month + "-01", end_date: last < today ? last : today };
}


// Match the calendar buckets returned by the board's asset-activity query.
export function skillPeriod(value: string, first: string, cutoff: string) {
  if (value === "year") return "month";
  if (value.startsWith("month:")) return "day";
  const monthIndex = (date: string) => Number(date.slice(0, 4)) * 12 + Number(date.slice(5, 7));
  const months = monthIndex(cutoff) - monthIndex(first) + 1;
  if (value.startsWith("dates:") && months === 1) return "day";
  return months > 24 ? "year" : "month";
}

export function rangeDays(value: string, cutoff: string, firstBucket?: string) {
  const range = parseDrilldownRange(value, cutoff);
  const start = toProductionDates(range, cutoff).start_date ?? firstBucket;
  if (!start) return null;
  const days = (Date.parse(cutoff) - Date.parse(start)) / 86400000 + 1;
  return Number.isFinite(days) && days > 0 ? days : null;
}
