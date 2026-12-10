import { Button, Input } from "@bisheng/ui";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { beijingDate, parseDrilldownRange, type DrilldownRange } from "../drilldownRange";
import { useText } from "./ActivityWidgets";

interface ProductionDateFilterProps {
  range: DrilldownRange;
  onChange: (range: DrilldownRange) => void;
}
export function ProductionDateFilter({ range, onChange }: ProductionDateFilterProps) {
  const t = useText();
  const { t: boardText } = useTranslation("companyBoards");
  const today = beijingDate();
  const [start, setStart] = useState(range.kind === "dates" ? range.start : "");
  const [end, setEnd] = useState(range.kind === "dates" ? range.end : "");
  const parsed = parseDrilldownRange("dates:" + start + ".." + end, today);
  return <>
    <label className="grid gap-1 text-sm">
      {t("productionFrom")}
      <Input type="date" value={start} max={end || today} onChange={e => setStart(e.target.value)} />
    </label>
    <label className="grid gap-1 text-sm">
      {t("productionTo")}
      <Input type="date" value={end} min={start} max={today} onChange={e => setEnd(e.target.value)} />
    </label>
    {start && end && parsed.kind !== "dates" &&
      <p role="alert" className="text-sm text-destructive">{boardText("range.invalidDates")}</p>}
    <Button type="button" disabled={parsed.kind !== "dates"} onClick={() => onChange(parsed)}>
      {t("productionApply")}
    </Button>
  </>;
}
