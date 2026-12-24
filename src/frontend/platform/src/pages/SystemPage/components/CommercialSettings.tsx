import { Button, Switch } from "@bisheng/ui";
import { useContext, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { locationContext } from "@/contexts/locationContext";
import { getCommercialFeatures, saveCommercialFeature, type CommercialFeatures, type FeatureKey } from "@/controllers/API/commercialFeatures";
import { showApiError } from "@/controllers/request";

export function CommercialSettings() {
  const { t } = useTranslation();
  const { appConfig, applyCommercialStatus } = useContext(locationContext);
  const [details, setDetails] = useState<CommercialFeatures>();
  const [saving, setSaving] = useState<FeatureKey>();
  const [failed, setFailed] = useState(false);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    if (saving) return;
    let active = true;
    getCommercialFeatures().then(result => {
      if (active) {
        setDetails(result);
        setFailed(false);
      }
    }).catch(() => { if (active) setFailed(true); });
    return () => { active = false; };
  }, [appConfig.workbenchControls, appConfig.isDashboardPro, retry, saving]);

  const handleChange = async (key: FeatureKey, value: boolean) => {
    if (!details || saving || failed) return;
    setSaving(key);
    try {
      const result = await saveCommercialFeature(details.revision, key, value);
      setDetails(result);
      applyCommercialStatus({
        commercial_controls: result.enabled.controls && (result.gateway_supported ?? !!appConfig.isPro),
        workbench_controls: result.enabled.controls,
        dashboard_pro: result.enabled.dashboard,
      });
    } catch (error) {
      setFailed(true);
      showApiError(error);
    } finally {
      setSaving(undefined);
    }
  };

  const localOnly = !(details?.gateway_supported ?? appConfig.isPro);
  return <section className="mb-5 shrink-0">
    <h2 className="mb-1 font-bold">{t("commercial.title")}</h2>
    {failed && <div role="alert" className="flex items-center gap-2">
      {t("commercial.unavailable")}
      <Button size="small" variant="outlined" onClick={() => setRetry(value => value + 1)}>{t("commercial.retry")}</Button>
    </div>}
    {details && (["controls", "dashboard"] as const).map(key => (
      <div key={key} className="flex items-center justify-between gap-4 border-b border-border py-2">
        <div>
          <div id={key + "-label"} className="text-sm font-medium">{t("commercial." + key)}</div>
          <p id={key + "-hint"} className="text-xs text-muted-foreground">
            {!details.supported[key] ? t("commercial.unsupported")
              : key === "controls" && localOnly ? t("commercial.localControlsHint")
              : t("commercial." + key + "Hint")}
          </p>
        </div>
        <Switch aria-labelledby={key + "-label"} aria-describedby={key + "-hint"}
          checked={details.enabled[key]} loading={saving === key}
          disabled={failed || !!saving || !details.supported[key]}
          onCheckedChange={value => handleChange(key, value)} />
      </div>
    ))}
  </section>;
}
