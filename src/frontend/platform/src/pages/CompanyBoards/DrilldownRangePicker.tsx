import { Button, Input, Segmented } from "@bisheng/ui";
import { Outlined } from "bisheng-icons";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/bs-ui/popover";
import { beijingDate, parseDrilldownRange, type DrilldownRange } from "./drilldownRange";
import { ProductionDateFilter } from "./prototype/ProductionDateFilter";

interface RangePickerProps {
  range: DrilldownRange;
  custom: boolean;
  onChange: (range: DrilldownRange) => void;
}
export function DrilldownRangePicker({ range, custom, onChange }: RangePickerProps) {
  const { t } = useTranslation("companyBoards", { keyPrefix: "range" });
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useState(range.kind);
  const today = beijingDate();
  const label = range.kind === "month" ? range.month : range.kind === "dates" ? range.start + " – " + range.end : t(range.kind);
  const choose = (value: DrilldownRange) => {
    onChange(value);
    setOpen(false);
  };
  function select(value: string) {
    if (value === "all" || value === "year") choose({ kind: value });
    if (value === "month" || value === "dates") setMode(value);
  }
  return <Popover open={open} onOpenChange={next => {
    if (next) setMode(range.kind);
    setOpen(next);
  }}>
    <PopoverTrigger asChild>
      <Button type="button" variant="outlined" color="default" className="gap-2" data-range-picker>
        <Outlined.Calendar aria-hidden /> {t("label")} · {label} <Outlined.Down aria-hidden />
      </Button>
    </PopoverTrigger>
    <PopoverContent align="end" aria-label={t("label")} className="w-80 space-y-3">
      <Segmented size="small" aria-label={t("label")} value={mode} onChange={select}
        options={["all", "year", "month", ...(custom || range.kind === "dates" ? ["dates"] : [])].map(value => ({ value, label: t(value) }))} />
      {mode === "month" && <MonthField initial={range.kind === "month" ? range.month : today.slice(0, 7)} choose={choose} />}
      {mode === "dates" && <ProductionDateFilter range={range} onChange={choose} />}
    </PopoverContent>
  </Popover>;
}
function MonthField({ initial, choose }: { initial: string; choose: RangePickerProps["onChange"] }) {
  const { t } = useTranslation("companyBoards");
  const [month, setMonth] = useState(initial);
  const range = parseDrilldownRange("month:" + month);
  return <div className="space-y-2">
    <Input aria-label={t("range.month")} type="month" max={beijingDate().slice(0, 7)} value={month} onChange={e => setMonth(e.target.value)} />
    <Button type="button" disabled={range.kind !== "month"} onClick={() => choose(range)}>{t("range.apply")}</Button>
  </div>;
}
