import { Button, Segmented, Tabs } from "@bisheng/ui";
import { Outlined } from "bisheng-icons";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useKnowledgePageScope } from "@/hooks/useKnowledgePageScope";
import { LoadingState } from "@/components/bs-icons/loading/LoadingState";
import { KnowledgeScopeUnavailable } from "./components/KnowledgeScopeUnavailable";
import DepartmentSpaces from "./DepartmentSpaces";
import KnowledgeQa from "./KnowledgeQa";
import { KnowledgeSpaceWorkspace } from "./KnowledgeSpaceWorkspace";

const pageWindow = window as Window & { LibPage?: { type: string } };
const adminPath = "/filelib?view=admin";
const statusPath = adminPath + "&section=status";

export default function KnowledgePage() {
  const { t } = useTranslation(["knowledge", "companyBoards"]);
  const { id } = useParams();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const { scopes, isLoading, canManage, retry } = useKnowledgePageScope();
  const [toolbarTarget, setToolbarTarget] = useState<HTMLDivElement | null>(
    null,
  );
  const [initialTab, setInitialTab] = useState(
    () => pageWindow.LibPage?.type || "file",
  );
  const views = params.getAll("view");
  const requested =
    views.length === 0
      ? id === undefined
        ? initialTab
        : "file"
      : views.length === 1
        ? views[0]
        : "file";
  const legacyStatus = requested === "spaces" && id === undefined;
  const showStatus = legacyStatus || (
    requested === "admin" && id === undefined && params.get("section") === "status"
  );
  const activeKey =
    (requested === "admin" || legacyStatus) && canManage
      ? "admin"
      : requested === "qa" && id === undefined
        ? "qa"
        : "file";
  useEffect(() => {
    if (legacyStatus && canManage) navigate(statusPath, { replace: true });
  }, [legacyStatus, canManage, navigate]);
  useEffect(() => {
    delete pageWindow.LibPage;
  }, []);
  const unavailable = isLoading ? (
    <LoadingState size="page" className="h-full" label={t("f118.loading_space")} />
  ) : (
    <KnowledgeScopeUnavailable
      action={<Button onClick={() => { void retry(); }}>{t("retry")}</Button>}
    />
  );
  const ordinary = scopes?.ordinary;
  const ordinaryContent = ordinary ? (
    <KnowledgeSpaceWorkspace
      key={JSON.stringify(ordinary)}
      scope={ordinary}
      routeId={id}
      active={activeKey === "file"}
    />
  ) : unavailable;
  const admin = scopes?.admin;
  const adminContent = canManage && admin ? (
    <div className="flex h-full min-h-0 flex-col">
      <Segmented
        aria-label={t("f118.manage_spaces")}
        className="mx-2 my-2 shrink-0 self-start"
        value={showStatus ? "status" : "spaces"}
        options={[
          { value: "spaces", label: t("companyBoards:spaces.directoryTitle") },
          { value: "status", label: t("companyBoards:spaces.statusTitle") },
        ]}
        onChange={(value) => navigate(value === "status" ? statusPath : adminPath)}
      />
      <div className="min-h-0 flex-1 overflow-auto">
        {showStatus ? (
          <DepartmentSpaces scope={admin} />
        ) : (
          <KnowledgeSpaceWorkspace
            key={JSON.stringify(admin)}
            scope={admin}
            routeId={id}
            active={activeKey === "admin"}
          />
        )}
      </div>
    </div>
  ) : unavailable;
  return (
    <div className="relative h-full w-full px-2 pt-4">
      <Tabs
        activeKey={activeKey}
        onChange={(key) => {
          setInitialTab("file");
          navigate(key === "file" ? "/filelib" : `/filelib?view=${key}`);
        }}
        extra={<div ref={setToolbarTarget} />}
        className="flex h-full w-full flex-col [&>div:first-child]:mx-2 [&>div:first-child]:shrink-0 [&>[role=tabpanel]]:min-h-0 [&>[role=tabpanel]]:flex-1"
        items={[
          {
            key: "file",
            label: t("f118.spaces"),
            icon: <Outlined.Books aria-hidden="true" />,
            children: ordinaryContent,
          },
          {
            key: "qa",
            label: t("lib.qaData", { ns: "bs" }),
            icon: <Outlined.BookOpenText aria-hidden="true" />,
            children: <KnowledgeQa toolbarTarget={toolbarTarget} />,
          },
          ...(canManage
            ? [
                {
                  key: "admin",
                  label: t("f118.manage_spaces"),
                  icon: <Outlined.Books aria-hidden="true" />,
                  children: adminContent,
                },
              ]
            : []),
        ]}
      />
    </div>
  );
}
