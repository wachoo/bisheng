import { type ReactNode, useContext, useLayoutEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { locationContext } from "@/contexts/locationContext";
import { useEditorDashboardStore } from "@/store/dashboardStore";
import { DashboardQueryKey, DashboardsQueryKey } from "./hook";

interface DashboardGateProps {
  children: ReactNode;
  advanced?: boolean;
}

export function DashboardGate({ children, advanced }: DashboardGateProps) {
  const { appConfig } = useContext(locationContext);
  const enabled: boolean | undefined = appConfig.isDashboardPro;
  const [mode, setMode] = useState<boolean>();
  const client = useQueryClient();
  const { t } = useTranslation();

  useLayoutEffect(() => {
    // Unmount consumers before removing their data and selecting the new default.
    const store = useEditorDashboardStore.getState();
    store.reset();
    store.setCurrentDashboardId("");
    client.removeQueries({ queryKey: [DashboardQueryKey] });
    client.removeQueries({ queryKey: [DashboardsQueryKey] });
    setMode(enabled);
  }, [client, enabled]);

  if (enabled === undefined || mode !== enabled) return null;
  if (advanced && !enabled) {
    return <p role="status" className="p-6 text-center">{t("commercial.closed")}</p>;
  }
  return <>{children}</>;
}
