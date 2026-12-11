import { Button, Pagination, SearchInput } from "@bisheng/ui";
import { useQuery } from "@tanstack/react-query";
import { useContext, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/bs-ui/sheet";
import { userContext } from "@/contexts/userContext";
import { getAssetDepartments } from "@/controllers/API/companyBoards";
import { managementRequestScope } from "@/controllers/managementScope";
import { usePaginationLocale } from "@/hooks/usePaginationLocale";
import { AssetDepartmentSetting, useAssetDepartmentPermission } from "@/pages/CompanyBoards/AssetDepartment";

const pageSize = 10;

export function PersonalSkillDepartmentSettings() {
    const { t } = useTranslation();
    const { t: tBoard } = useTranslation("companyBoards");
    const { user } = useContext(userContext);
    const canAssign = useAssetDepartmentPermission();
    const paginationLocale = usePaginationLocale();
    const [open, setOpen] = useState(false);
    const [input, setInput] = useState("");
    const [search, setSearch] = useState("");
    const [page, setPage] = useState(1);
    const managementTenant = managementRequestScope();
    const query = useQuery({
        queryKey: ["company-boards", "asset-departments", "personal-skills", user?.user_id, user?.tenant_id, managementTenant, search, page],
        queryFn: async () => {
            const result = await getAssetDepartments({ kind: "skill", personal_only: true, search, page, page_size: pageSize }, managementTenant);
            return { ...result, scopeTenant: managementTenant ?? managementRequestScope() };
        },
        enabled: open && canAssign,
    });
    const { data } = query;

    useEffect(() => {
        const close = () => {
            setOpen(false);
            setInput("");
            setSearch("");
            setPage(1);
        };
        window.addEventListener("bisheng:management-scope-changed", close);
        return () => window.removeEventListener("bisheng:management-scope-changed", close);
    }, []);

    if (!canAssign) return null;

    return (
        <>
            <Button type="button" variant="outlined" onClick={() => setOpen(true)}>
                {t("skillManage.personalDepartmentSettings")}
            </Button>
            <Sheet open={open} onOpenChange={setOpen}>
                <SheetContent className="flex w-[92vw] flex-col overflow-y-auto sm:max-w-[680px]">
                    <SheetHeader>
                        <SheetTitle>{t("skillManage.personalDepartmentSettings")}</SheetTitle>
                    </SheetHeader>
                    <form className="flex gap-2" onSubmit={event => {
                        event.preventDefault();
                        setSearch(input.trim());
                        setPage(1);
                    }}>
                        <SearchInput
                            aria-label={t("skillManage.searchPersonalSkill")}
                            placeholder={t("skillManage.searchPersonalSkill")}
                            maxLength={200}
                            value={input}
                            onChange={event => setInput(event.target.value)}
                        />
                        <Button type="submit" variant="outlined">{tBoard("assetDepartments.search")}</Button>
                    </form>
                    {query.isError
                        ? <p role="alert">{tBoard("loadFailed")}{" "}
                            <Button variant="text" onClick={() => void query.refetch()}>{tBoard("retry")}</Button>
                        </p>
                        : data
                            ? <>
                                {data.items.length === 0 && (
                                    <p className="py-4 text-sm text-muted-foreground">
                                        {t(search ? "skillManage.noMatch" : "skillManage.personalDepartmentEmpty")}
                                    </p>
                                )}
                                <ul className="divide-y">
                                    {data.items.map(item => (
                                        <li key={item.id} className="space-y-2 py-3">
                                            <p className="break-words text-sm font-medium">{item.name}</p>
                                            <AssetDepartmentSetting assetId={item.id} assetName={item.name}
                                                assignment={{ item, departments: data.departments, scopeTenant: data.scopeTenant }} />
                                        </li>
                                    ))}
                                </ul>
                                {data.total > pageSize && <Pagination locale={paginationLocale} current={page}
                                    pageSize={pageSize} total={data.total} showTotal onChange={setPage} />}
                            </>
                            : <p role="status">{tBoard("loading")}</p>}
                </SheetContent>
            </Sheet>
        </>
    );
}
