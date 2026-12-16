import { describe, expect, it } from "vitest";
import { detailRanges, rangeDays, skillPeriod, parseDrilldownRange, serializeDrilldownRange, toProductionDates } from "./drilldownRange";

const today = "2026-12-08";
const keys = (search: string) => detailRanges(new URLSearchParams(search), today).map(serializeDrilldownRange);

describe("drilldown range links", () => {
  it.each(["strategy:annual", "labor:year", "deliveries:year", "activity-new"])("defaults %s to all", target => {
    expect(keys("detail=" + target + "&period=2025-11")).toEqual(["all"]);
  });
  it.each(["strategy:month:11", "deliveries:11", "labor:11", "asset:app:a?window=month&month=11"])("uses the explicit chart year for %s", target => {
    expect(keys("detail=" + encodeURIComponent(target) + "&period=2025-11")).toEqual(["month:2025-11"]);
    expect(keys("detail=" + encodeURIComponent(target))).toEqual(["month:2026-11"]);
  });
  it("gives each level its own range and rejects invalid explicit values before legacy fallback", () => {
    expect(keys("detail=labor:11&detail=deliveries:11&detailRange=year&detailRange=month:2027-01")).toEqual(["year", "all"]);
    expect(keys("detail=strategy:annual&detail=deliveries:2026-11-29..2026-12-02&detailRange=year")).toEqual(["year", "dates:2026-11-29..2026-12-02"]);
    expect(keys("detail=deliveries&start_date=2026-05-11&end_date=2026-05-31")).toEqual(["dates:2026-05-11..2026-05-31"]);
    expect(keys("detail=labor:11&labor-range=2026-05-11..2026-05-31")).toEqual(["dates:2026-05-11..2026-05-31"]);
  });
  it("distinguishes daily, monthly and annual Skill buckets even when the first use was mid-month", () => {
    expect(skillPeriod("all", "2024-11-20", today)).toBe("year");
    expect(skillPeriod("all", "2025-01-20", today)).toBe("month");
    expect(skillPeriod("all", "2026-12-02", today)).toBe("month");
    expect(skillPeriod("year", "2026-01-01", today)).toBe("month");
    expect(skillPeriod("month:2026-12", "2026-12-01", today)).toBe("day");
    expect(skillPeriod("dates:2026-11-29..2026-12-08", "2026-11-29", today)).toBe("month");
  });

  it("uses explicit inclusive dates or the first dated bucket for the daily average", () => {
    expect(rangeDays("year", "2024-03-01")).toBe(61);
    expect(rangeDays("dates:2025-11-29..2025-12-02", "2025-12-02")).toBe(4);
    expect(rangeDays("all", "2026-12-08", "2025-12-01")).toBe(373);
    expect(rangeDays("all", "2026-12-08")).toBeNull();
  });
  it("uses inclusive Beijing dates for production requests", () => {
    expect(toProductionDates(parseDrilldownRange("month:2024-02", today), today)).toEqual({start_date:"2024-02-01",end_date:"2024-02-29"});
    expect(toProductionDates(parseDrilldownRange("year", today), today)).toEqual({start_date:"2026-01-01",end_date:today});
    expect(parseDrilldownRange("dates:2025-02-29..2025-03-01",today)).toEqual({kind:"all"});
  });
  it("rejects explicit dates outside the range supported by the reporting APIs", () => {
    for (const range of ["month:0001-01", "month:1000-01", "dates:1000-01-01..1000-01-03"]) {
      expect(parseDrilldownRange(range, today)).toEqual({ kind: "all" });
    }
    expect(parseDrilldownRange("dates:1000-01-02..1000-01-03", today)).toEqual({
      kind: "dates", start: "1000-01-02", end: "1000-01-03",
    });
  });
});
