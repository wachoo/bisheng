import request from "@/controllers/request";

export type FeatureKey = "controls" | "dashboard";
export interface CommercialFeatures {
  revision: number;
  gateway_supported?: boolean;
  supported: Record<FeatureKey, boolean>;
  enabled: Record<FeatureKey, boolean>;
}

export interface CommercialStatus {
  commercial_controls: boolean;
  workbench_controls?: boolean;
  dashboard_pro: boolean;
}

const path = "/api/v1/settings/commercial-features";
const options = { managementContext: "independent" as const, silent: true };

export const getCommercialFeatures = () =>
  request.get<unknown, CommercialFeatures>(path, options);

export const saveCommercialFeature = (revision: number, key: FeatureKey, value: boolean) =>
  request.put<unknown, CommercialFeatures>(path, { revision, [key]: value }, options);

export const getCommercialStatus = () =>
  request.get<unknown, CommercialStatus>("/api/v1/env/commercial-features", { ...options, timeout: 2000 });
