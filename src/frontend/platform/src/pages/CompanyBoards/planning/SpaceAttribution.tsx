import { Button, Checkbox } from "@bisheng/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useContext, useState } from "react";
import { useTranslation } from "react-i18next";
import { userContext } from "@/contexts/userContext";
import { readSpaceAttribution, writeSpaceAttribution, type SpaceRuleScope } from "@/controllers/API/spaceAttribution";
import { showApiError } from "@/controllers/request";
import "./plan.css";

export function SpaceAttribution() {
  const { t } = useTranslation("companyBoards");
  const { user } = useContext(userContext);
  const cache = useQueryClient();
  const query = useQuery({ queryKey: ["company-boards", "space-attribution", user?.tenant_id, user?.user_id], queryFn: readSpaceAttribution });
  const [scope, setScope] = useState<SpaceRuleScope>("department");
  const [selected, setSelected] = useState<number[]>([]);
  const [topic, setTopic] = useState("");
  const [category, setCategory] = useState("");
  const [filter, setFilter] = useState("");
  const [notice, setNotice] = useState("");
  const action = useMutation({
    mutationFn: (clear: boolean) => writeSpaceAttribution({scope, ids: selected, clear, topic: topic || null, knowledge_category_id: category || null}),
    onSuccess: async ({ changed }) => {
      setSelected([]);
      setNotice(t("spaces.saved", { count: changed }));
      await cache.invalidateQueries({queryKey: ["company-boards"]});
    },
    onError: showApiError,
  });
  if (query.isError) return <div role="alert">{t("loadFailed")} <Button onClick={() => void query.refetch()}>{t("retry")}</Button></div>;
  if (!query.data) return <p role="status">{t("loading")}</p>;
  const data = query.data;
  const choices = scope === "department" ? data.departments : data.spaces;
  return <section className="plan-panel space-y-4">
    <div className="flex flex-wrap items-center gap-3">
      <label>{t("spaces.by")} <select value={scope} onChange={e => {setScope(e.target.value as SpaceRuleScope); setSelected([]); setFilter(""); setNotice("");}}>
        <option value="department">{t("spaces.department")}</option><option value="space">{t("spaces.space")}</option>
      </select></label>
      <input aria-label={t("spaces.search")} placeholder={t("spaces.search")} value={filter} onChange={e => setFilter(e.target.value)} />
    </div>
    <div className="max-h-[44vh] overflow-auto"><table className="plan-table">
      <thead><tr><th>{t("spaces.select")}</th><th>{t("spaces.name")}</th><th>{t("spaces.topic")}</th><th>{t("spaces.category")}</th></tr></thead>
      <tbody>{choices.filter(row => row.name.toLocaleLowerCase().includes(filter.trim().toLocaleLowerCase())).map(row => {
        const inherited = "department_id" in row ? data.rules["department:" + row.department_id] : undefined;
        const rule = data.rules[scope + ":" + row.id] ?? inherited;
        const checked = selected.includes(row.id);
        return <tr key={row.id}><td><Checkbox aria-label={row.name} checked={checked} disabled={action.isLoading || (!checked && selected.length >= 500)}
          onCheckedChange={() => {setNotice(""); setSelected(prev => prev.includes(row.id) ? prev.filter(id => id !== row.id) : [...prev, row.id]);}} /></td>
          <th scope="row">{row.name}</th><td>{rule?.topic_name || data.topics.find(i => i.id === data.default_topic)?.name || "—"}</td>
          <td>{rule?.knowledge_category_name || data.categories.find(i => i.id === data.default_knowledge_category_id)?.name}</td></tr>;
      })}</tbody>
    </table>{!choices.length && <p className="p-3">{t("spaces.empty")}</p>}</div>
    <div className="flex flex-wrap items-center gap-3">
      <label>{t("spaces.topic")} <select value={topic || data.default_topic || ""} onChange={e => setTopic(e.target.value)}>
        {!data.default_topic && <option value="">—</option>}
        {data.topics.map(i => <option key={i.id} value={i.id}>{i.name}</option>)}</select></label>
      <label>{t("spaces.category")} <select value={category || data.default_knowledge_category_id} onChange={e => setCategory(e.target.value)}>
        {data.categories.map(i => <option key={i.id} value={i.id}>{i.name}</option>)}</select></label>
      <Button disabled={!selected.length || action.isLoading} onClick={() => action.mutate(false)}>{t("spaces.apply", {count:selected.length})}</Button>
      <Button variant="outlined" disabled={!selected.length || action.isLoading} onClick={() => action.mutate(true)}>{t("spaces.inherit")}</Button>
    </div>
    {notice && <p role="status">{notice}</p>}
  </section>;
}
