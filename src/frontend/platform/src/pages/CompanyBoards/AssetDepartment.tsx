import { Button, toast } from "@bisheng/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useContext, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { TreeDepartmentSelect } from "@/components/bs-comp/department";
import { userContext } from "@/contexts/userContext";
import {
  getAssetDepartment,
  saveAssetDepartment,
  type AssetDepartmentChoice,
  type AssetDepartmentItem,
} from "@/controllers/API/companyBoards";
import { showApiError } from "@/controllers/request";
import { managementRequestScope } from "@/controllers/managementScope";
import { assetDepartmentTree } from "./assetDepartmentTree";

interface Assignment {
  item: AssetDepartmentItem;
  departments: AssetDepartmentChoice[];
  scopeTenant?: number | null;
}

interface AssetDepartmentSettingProps {
  assetId: string;
  assetName: string;
  enabled?: boolean;
  assignment?: Assignment;
}

export function useAssetDepartmentPermission(): boolean {
  const { user } = useContext(userContext);
  return user?.is_global_super === true;
}

export function AssetDepartmentSetting(props: AssetDepartmentSettingProps) {
  const canAssign = useAssetDepartmentPermission();
  if (!canAssign || props.enabled === false || !props.assetId) return null;
  return <AssetDepartmentEditor {...props} />;
}

function AssetDepartmentEditor({ assetId, assetName, assignment }: AssetDepartmentSettingProps) {
  const { t } = useTranslation("companyBoards");
  const { user } = useContext(userContext);
  const managementTenant = managementRequestScope();
  const query = useQuery({
    queryKey: ["company-boards", "asset-departments", user?.user_id, managementTenant ?? user?.tenant_id, assetId],
    queryFn: async () => {
      const data = await getAssetDepartment(assetId);
      return { ...data, scopeTenant: managementRequestScope() };
    },
    enabled: !assignment,
  });

  const data = assignment ?? query.data;
  return <div className="min-w-0 space-y-1">
    <div className="text-body text-text-2">{t("assetDepartments.field")}</div>
    {data
      ? <DepartmentField key={assetId} {...data} assetName={assetName} />
      : <div className="flex items-center gap-2 text-caption">
          <span role={query.isError ? "alert" : "status"}>{t(query.isError ? "loadFailed" : "loading")}</span>
          {query.isError && <Button type="button" variant="text" size="small" onClick={() => void query.refetch()}>
            {t("retry")}
          </Button>}
        </div>}
  </div>;
}

function DepartmentField({ item, departments, scopeTenant, assetName }: Assignment & { assetName: string }) {
  const { t } = useTranslation("companyBoards");
  const cache = useQueryClient();
  const original = item.override_department_id;
  const currentDepartment = departments.find(department => department.id === item.department_id)?.name;
  const automaticLabel = original == null && currentDepartment
    ? t("assetDepartments.automaticCurrent", { department: currentDepartment })
    : t("assetDepartments.automatic");
  const tree = useMemo(() => assetDepartmentTree(departments, scopeTenant), [departments, scopeTenant]);
  const [draft, setDraft] = useState<{ value: number | null; revision: number }>();
  const save = useMutation({
    mutationFn: ({ value, revision }: NonNullable<typeof draft>) =>
      saveAssetDepartment(item.id, value, revision, scopeTenant ?? null),
    onSuccess: async () => {
      await Promise.all([
        cache.invalidateQueries({ queryKey: ["company-boards"] }),
        cache.invalidateQueries({ queryKey: ["company-board-monitoring"] }),
      ]);
      setDraft(undefined);
      toast.show({ type: "success", message: t("assetDepartments.saved") });
    },
    onError: (error) => {
      showApiError(error);
      setDraft(undefined);
      void cache.invalidateQueries({ queryKey: ["company-boards", "asset-departments"] });
    },
  });
  return <div className="flex flex-wrap items-center gap-2">
    <TreeDepartmentSelect className="min-w-48 flex-1" modal={false} treeVariant="navigation"
      aria-label={t("assetDepartments.editAsset", { name: assetName })}
      dataSource={tree}
      allowNone
      noneLabel={automaticLabel}
      disabled={save.isLoading}
      value={draft ? draft.value : original}
      onChange={value => setDraft({ value, revision: item.revision })}
    />
    <Button type="button" variant="outlined" disabled={!draft || draft.value === original || save.isLoading}
      onClick={() => { if (draft) save.mutate(draft); }}>
      {t("assetDepartments.save")}
    </Button>
  </div>;
}
