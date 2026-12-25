import { healthResponse } from "@/components/healthResponse";
import { useContext, useEffect, useState, useSyncExternalStore } from "react";
import { useTranslation } from "react-i18next";
import { userContext } from "@/contexts/userContext";
import { managementRequestScope } from "@/controllers/managementScope";
import { requestHealth } from "@/controllers/API/assetHealth";
import type { EntryHealth } from "@/controllers/API/companyMonitoring";

function subscribe(fn: () => void) {
  window.addEventListener("bisheng:management-scope-changed", fn);
  return () => window.removeEventListener("bisheng:management-scope-changed", fn);
}

interface Props { assetKey: string }

export function AssetHealth({ assetKey }: Props) {
  const { t } = useTranslation("companyBoards", { keyPrefix: "pulse" });
  const user = useContext(userContext)?.user;
  const tenant = useSyncExternalStore(subscribe, managementRequestScope);
  const scope = [user?.user_id, user?.tenant_id, tenant].join(":");
  const [state, setState] = useState<{ scope: string; assetKey: string; value?: EntryHealth }>();
  useEffect(() => {
    if (!user?.user_id) return;
    let sequence = 0;
    const refresh = () => {
      if (document.hidden) return;
      const id = ++sequence;
      requestHealth(scope, assetKey, value => {
        if (sequence === id) setState({ scope, assetKey, value });
      });
    };
    refresh();
    const timer = window.setInterval(refresh, 60_000);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      sequence++;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [assetKey, scope, user?.user_id]);
  const value = state?.scope === scope && state.assetKey === assetKey ? state.value : undefined;
  if (!value) return null;
  const label = t(value.status);
  const title = [t("title"), label, t("proof." + value.evidence_type, { defaultValue: t("unknown") }),
    value.reason !== "recent_success" && t("reason." + value.reason, { defaultValue: "" }),
    healthResponse(value, t), value.checked_at && new Date(value.checked_at).toLocaleString()].filter(Boolean).join(" · ");
  const tone = { normal: "text-success", abnormal: "text-error", checking: "text-warning", unknown: "text-text-3" };
  return <span title={title} aria-label={title} className={`shrink-0 whitespace-nowrap text-xs ${tone[value.status]}`}>{label}</span>;
}
