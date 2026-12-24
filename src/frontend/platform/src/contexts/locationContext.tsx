// @ts-strict-ignore
import { getCommercialStatus, type CommercialStatus } from "@/controllers/API/commercialFeatures";
import { createContext, ReactNode, useEffect, useState, useRef, useCallback } from "react";
import { getAppConfig, getWorkstationConfigApi } from "../controllers/API";

// Deployment-configurable help entry (`env.help_doc_url`); the fallback keeps
// older deployments, whose stored config predates the key, working.
export const DEFAULT_HELP_DOC_URL =
  "https://page.weixin.qq.com/smartpage/p/b1_ARQAdgbLAEYLynxkTJYQdi1Epog?_cef_session_id_=TrkxINK41hx&p=1jigjo&loadStart=1796870625273";

//types for location context
type locationContextType = {
  current: Array<string>;
  setCurrent: (newState: Array<string>) => void;
  isStackedOpen: boolean;
  setIsStackedOpen: (newState: boolean) => void;
  showSideBar: boolean;
  setShowSideBar: (newState: boolean) => void;
  extraNavigation: {
    title: string;
    options?: Array<{
      name: string;
      href: string;
      icon: any;
      children?: Array<any>;
    }>;
  };
  setExtraNavigation: (newState: {
    title: string;
    options?: Array<{
      name: string;
      href: string;
      icon: any;
      children?: Array<any>;
    }>;
  }) => void;
  extraComponent: any;
  setExtraComponent: (newState: any) => void;
  appConfig: any;
  applyCommercialStatus: (status: CommercialStatus) => void;
  reloadConfig: () => void
};

//initial value for location context
const initialValue = {
  //actual
  current: window.location.pathname.replace(/\/$/g, "").split("/"),
  isStackedOpen:
    window.innerWidth > 1024 && window.location.pathname.split("/")[1]
      ? true
      : false,
  setCurrent: () => { },
  setIsStackedOpen: () => { },
  showSideBar: window.location.pathname.split("/")[1] ? true : false,
  setShowSideBar: () => { },
  extraNavigation: { title: "" },
  setExtraNavigation: () => { },
  extraComponent: <></>,
  setExtraComponent: () => { },
  appConfig: { libAccepts: [], versionManagementEnabled: false, helpDocUrl: DEFAULT_HELP_DOC_URL },
  applyCommercialStatus: () => {},
  reloadConfig: () => { }
};

export const locationContext = createContext<locationContextType>(initialValue);

export function LocationProvider({ children }: { children: ReactNode }) {
  const [current, setCurrent] = useState(initialValue.current);
  const [isStackedOpen, setIsStackedOpen] = useState(
    initialValue.isStackedOpen
  );
  const [showSideBar, setShowSideBar] = useState(initialValue.showSideBar);
  const [extraNavigation, setExtraNavigation] = useState({ title: "" });
  const [extraComponent, setExtraComponent] = useState(<></>);
  const [appConfig, setAppConfig] = useState<any>({
    libAccepts: [],
    noFace: true,
    versionManagementEnabled: false,
    helpDocUrl: DEFAULT_HELP_DOC_URL,
  })

  const revision = useRef(0);
  const applyCommercialStatus = useCallback((status: CommercialStatus) => {
    revision.current++;
    const workbenchControls = status.workbench_controls ?? status.commercial_controls;
    setAppConfig(prev => {
      if (prev.commercialControls === status.commercial_controls &&
          prev.workbenchControls === workbenchControls && prev.isDashboardPro === status.dashboard_pro) return prev;
      return { ...prev, workbenchControls, commercialControls: status.commercial_controls, isDashboardPro: status.dashboard_pro };
    });
  }, []);

  useEffect(() => {
    let active = true;
    const sync = async () => {
      if (document.hidden || !navigator.onLine || !/\/(sys|build|assistant|flow|dashboard|dsh)(\/|$)/.test(location.pathname)) return;
      const start = revision.current;
      try {
        const status = await getCommercialStatus();
        if (active && start === revision.current) applyCommercialStatus(status);
      } catch {
        // A missed refresh retries on the next tick. The API enforces advanced access.
      }
    };
    const timer = setInterval(sync, 3000);
    document.addEventListener("visibilitychange", sync);
    window.addEventListener("online", sync);
    return () => {
      active = false;
      clearInterval(timer);
      document.removeEventListener("visibilitychange", sync);
      window.removeEventListener("online", sync);
    };
  }, [applyCommercialStatus]);

  const loadConfig = () => {
    const start = revision.current;
    getAppConfig()
      .then(res => {
        // Set all config values that come from getAppConfig
        setAppConfig((prev) => ({
          ...prev,
          isDev: res.env === 'dev',
          libAccepts: res.uns_support,
          officeUrl: res.office_url,
          dialogTips: res.dialog_tips,
          dialogQuickSearch: res.dialog_quick_search,
          websocketHost: res.websocket_url,
          isPro: !!res.pro,
          ...(start === revision.current && {
            commercialControls: res.commercial_controls ?? !!res.pro,
            workbenchControls: res.workbench_controls ?? res.commercial_controls ?? !!res.pro,
            isDashboardPro: !!res.dashboard_pro,
          }),
          platformReleaseNotice: res.platform_release_note ?? null,
          chatPrompt: !!res.application_usage_tips,
          noFace: !res.show_github_and_help,
          helpDocUrl: res.help_doc_url ?? DEFAULT_HELP_DOC_URL,
          register: !!res.enable_registration,
          uploadFileMaxSize: res.uploaded_files_maximum_size || 50,
          uploadMediaMaxSize: res.uploaded_media_maximum_size ?? 1024,
          enableMediaUpload: !!res.enable_media_upload,
          enableEtl4lm: res.enable_etl4lm,
          multiTenantEnabled: !!res.multi_tenant_enabled,
          // F049 / M14: gates the three `local_dev_toolkit` scopes and the
          // owner-picker deploy notice. Independent of the management-console
          // switch below (open_api.management_ui_enabled).
          openPlatformEnabled: !!res.open_platform_enabled,
          // F054: gates the third build-page type, the hosted-app detail page
          // and the `apps/*` guide copy. Deployment-level, not a tenant
          // preference — it only changes when config.yaml changes.
          appRuntimeEnabled: !!res.app_runtime_enabled,
          remoteDifyEnabled: !!res.remote_dify_enabled,
          // F053: personal access tokens (user-side) and the service-account /
          // personal-token management tabs on the system page.
          personalTokenEnabled: !!res.personal_token_enabled,
          openApiManagementEnabled: !!res.open_api_management_enabled,
          // Off unless an operator turned it on: the builder marks the node as
          // disabled rather than letting the author discover it at run time.
          codeNodeEnabled: !!res.workflow?.code_node_enabled,
          versionManagementEnabled: res.knowledges?.version_management?.enabled === true,
        }));

        // backend version
        res.version && console.log(
          "%cversion " + res.version,
          "background-color:#024de3;color:#fff;font-weight:bold;font-size: 38px;" +
          "padding: 6px 12px;font-family:'american typewriter';text-shadow:1px 1px 3px black;"
        );

        // Then get workstation config separately
        return getWorkstationConfigApi("navigation")
          .then(bench => {
            // Only update the benchMenu property
            setAppConfig(prev => ({
              ...prev,
              benchMenu: bench?.menuShow ?? true,
              worksapceIcon: bench?.assistantIcon?.image ?? '',
            }));
          })
          .catch(error => {
            console.error('Failed to get workstation config:', error);
            // Set default value for benchMenu if the request fails
            setAppConfig(prev => ({
              ...prev,
              benchMenu: false
            }));
          });
      })
      .catch(error => {
        console.error('Failed to get app config:', error);
        // You might want to set some default values here if the main config fails
      });
  }

  // Load instance configuration.
  useEffect(() => {
    loadConfig()
  }, [])

  return (
    <locationContext.Provider
      value={{
        isStackedOpen,
        setIsStackedOpen,
        current,
        setCurrent,
        showSideBar,
        setShowSideBar,
        extraNavigation,
        setExtraNavigation,
        extraComponent,
        setExtraComponent,
        appConfig,
        applyCommercialStatus,
        reloadConfig: loadConfig,
      }}
    >
      {children}
    </locationContext.Provider>
  );
}
