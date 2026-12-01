import { Button, Input } from "@bisheng/ui";
import { Outlined } from "bisheng-icons";
import { useState } from "react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/bs-ui/popover";
import type { ProductionRange } from "@/controllers/API/companyProduction";
import { useText } from "./ActivityWidgets";

export function ProductionDateFilter({ range, onChange }: {
  range: ProductionRange;
  onChange: (range: ProductionRange) => void;
}) {
  const t = useText();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(range);
  const reversed = !!(draft.start_date && draft.end_date && draft.start_date > draft.end_date);
  function apply(value: ProductionRange) {
    onChange(value);
    setOpen(false);
  }
  return (
    <Popover open={open} onOpenChange={next => {
      if (next) setDraft(range);
      setOpen(next);
    }}>
      <PopoverTrigger asChild>
        <Button type="button" variant="outlined" color="default" className="gap-2">
          <Outlined.Calendar aria-hidden />
          <span>{t("productionDateRange")}</span>
          <span>{range.start_date && range.end_date ? [range.start_date, range.end_date].join(" – ") : t("productionAllDates")}</span>
          <Outlined.Down aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" aria-label={t("productionDateRange")} className="w-80 space-y-3">
        <label className="grid gap-1 text-sm">
          {t("productionFrom")}
          <Input type="date" value={draft.start_date ?? ""}
            onChange={e => setDraft({ ...draft, start_date: e.target.value })} />
        </label>
        <label className="grid gap-1 text-sm">
          {t("productionTo")}
          <Input type="date" value={draft.end_date ?? ""} min={draft.start_date}
            onChange={e => setDraft({ ...draft, end_date: e.target.value })} />
        </label>
        {reversed && <p role="alert" className="text-sm text-destructive">{t("productionRangeInvalid")}</p>}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="text" color="default" onClick={() => apply({})}>{t("productionClear")}</Button>
          <Button type="button" disabled={!draft.start_date || !draft.end_date || reversed}
            onClick={() => apply(draft)}>{t("productionApply")}</Button>
        </div>
      </PopoverContent>
    </Popover>
  );
}
