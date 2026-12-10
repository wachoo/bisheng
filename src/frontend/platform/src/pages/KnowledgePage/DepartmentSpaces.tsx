import { Button } from "@bisheng/ui";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { getSpaceStatus } from "@/controllers/API/departmentKnowledgeSpace";
import type { KnowledgeQueryScope } from "@/controllers/hooks/knowledge";

export default function DepartmentSpaces({ scope }: { scope: KnowledgeQueryScope }) {
  const { t } = useTranslation("companyBoards");
  const [departmentOnly, setDepartmentOnly] = useState(true);
  const status = useQuery({
    queryKey: ["knowledge-space-status", scope.identityKey, scope.tenantId, departmentOnly],
    queryFn: () => getSpaceStatus(departmentOnly, scope.tenantId),
  });
  return <section className="mx-2 space-y-4">
    <div className="flex items-center justify-between gap-3">
      <label>{t("spaces.scope")} <select value={departmentOnly ? "department" : "all"} onChange={e => setDepartmentOnly(e.target.value === "department")}>
        <option value="department">{t("spaces.departmentSpaces")}</option><option value="all">{t("spaces.all")}</option>
      </select></label>
    </div>
    {status.isError ? <p role="alert">{t("loadFailed")} <Button onClick={() => void status.refetch()}>{t("retry")}</Button></p> :
      status.isLoading ? <p role="status">{t("loading")}</p> :
      <div className="overflow-auto"><table className="w-full text-left text-sm">
        <thead><tr>{["name", "department", "status", "access", "display"].map(key => <th key={key} className="p-2" scope="col">{t("spaces." + key)}</th>)}</tr></thead>
        <tbody>{status.data?.map(row => <tr className="border-t" key={row.id}>
          <th className="p-2" scope="row">{row.name}</th><td>{row.department_name || "—"}</td>
          <td>{t("spaces.states." + row.state)}</td><td>{t("spaces.accessTypes." + row.auth_type)}</td>
          <td>{row.department_id ? t(row.is_hidden ? "spaces.hidden" : "spaces.shown") : "—"}</td>
        </tr>)}</tbody>
      </table>{!status.data?.length && <p className="p-3">{t("spaces.empty")}</p>}</div>}
  </section>;
}
