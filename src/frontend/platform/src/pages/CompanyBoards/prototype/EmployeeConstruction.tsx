import { useQuery } from "@tanstack/react-query";
import { useContext, useState } from "react";
import { useTranslation } from "react-i18next";
import { userContext } from "@/contexts/userContext";
import { getEmployeeConstruction } from "@/controllers/API/companyBoards";
import { BoardLayerContext, useLayerPage } from "../BoardLayerContext";
import { Link, Options, Panel, Table, TrendNotice } from "./ActivityWidgets";
import type { PrototypeDetailProps } from "./types";

const pageSize = 20;

export function EmployeeConstruction({ open, range }: Pick<PrototypeDetailProps, "open" | "range">) {
  const { t } = useTranslation("companyBoards");
  const { user } = useContext(userContext);
  const { active } = useContext(BoardLayerContext);
  const [department, setDepartment] = useState("all");
  const [search, setSearch] = useState("");
  const [page, setPage] = useLayerPage();
  const params = {
    detail_range: range, department: department === "all" ? undefined : department,
    search: search.trim(), page, page_size: pageSize,
  };
  const query = useQuery({
    queryKey: ["company-boards", "employee-construction", user?.user_id, user?.tenant_id, params],
    queryFn: () => getEmployeeConstruction(params),
    enabled: active,
    keepPreviousData: true,
  });
  const result = query.data;
  return <>
    <div className="al-toolbar">
      <Options label={t("range.department")} value={department}
        set={value => { setDepartment(value); setPage(1); }}
        options={[["all", t("range.allDepartments")], ...(result?.departments ?? []).map(d => [String(d.id), d.name]), ["unassigned", t("range.unassigned")]]} />
      <input className="al-search" aria-label={t("range.search")} placeholder={t("range.search")} value={search} maxLength={200}
        onChange={e => { setSearch(e.target.value); setPage(1); }} />
    </div>
    <Panel title={t("range.employee")}>
      {query.isError ? <TrendNotice retry={query.refetch} /> : !result || query.isPreviousData ? <p role="status">{t("loading")}</p> :
        <Table heads={["asset", "type", "department", "published", "topics"].map(k => t("range." + k))}
          rows={result.data.map(row => [
            <Link open={open} to={"asset:" + row.asset_key} title={row.name} />, t("range.employee"),
            row.department_name ?? t("range.unassigned"), row.effective_date, row.topic_names.join(" / ") || "—",
          ])}
          pageSize={pageSize} pagination={{ page, total: result.total, setPage }} />}
    </Panel>
  </>;
}
