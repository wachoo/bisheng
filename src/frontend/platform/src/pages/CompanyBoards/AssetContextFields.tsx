import { isApiError } from "@bisheng/api-client";
import { Button, Select } from "@bisheng/ui";
import { forwardRef, useEffect, useId, useImperativeHandle, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import request, { showApiError } from "@/controllers/request";
import { useSelectLabels } from "@/components/bs-comp/formFields/useSelectLabels";

type Kind = "assistant" | "flow" | "app" | "knowledge" | "skill" | "toolset";
interface Context {
  year: number;
  default_topic: string | null;
  topics: { id: string; name: string }[];
  categories: { id: string; name: string }[];
  revision: number;
  topic: string | null;
  default_knowledge_category_id?: string;
  knowledge_category_id?: string | null;
  knowledge_category_name?: string | null;
}
interface Props {
  assetKey?: string;
  knowledge?: boolean;
  saveButton?: React.ReactNode;
  managementTenantId?: number | null;
  disabled?: boolean;
  onDirtyChange?: (dirty: boolean) => void;
}
export interface AssetContextHandle {
  persist: (
    kind: Kind,
    saveAsset: () => Promise<string | number>,
    onPartialSave?: (status: "unavailable" | "failed" | "unconfirmed") => void,
  ) => Promise<string | number>;
}
const base = "/api/v1/company-boards/asset-context";
const boardLedgerConflict = 17102;

function contextPath(assetKey?: string) {
  return base + (assetKey ? "/" + encodeURIComponent(assetKey) : "/options");
}

function managementScopeConfig(tenantId?: number | null) {
  if (tenantId == null) return undefined;
  return { headers: { "X-Management-Tenant": String(tenantId) } };
}

async function readContext(assetKey?: string, tenantId?: number | null): Promise<Context> {
  const data = await request.get<unknown, Context>(contextPath(assetKey), {
    silent: true,
    ...managementScopeConfig(tenantId),
  });
  return {
    ...data,
    topic: (assetKey ? data.topic : data.default_topic) ?? null,
    revision: data.revision ?? 0,
    knowledge_category_id: (assetKey ? data.knowledge_category_id : data.default_knowledge_category_id) ?? null,
  };
}

function contextUnavailable(error: unknown) {
  return isApiError(error) && (
    error.status_code === 403 || error.status_code === 404 ||
    error.httpStatus === 403 || error.httpStatus === 404
  );
}

export const AssetContextFields = forwardRef<AssetContextHandle, Props>(function AssetContextFields(props, ref) {
  return <AssetFields key={JSON.stringify([props.assetKey, props.managementTenantId])} {...props} ref={ref}/>;
});

const AssetFields = forwardRef<AssetContextHandle, Props>(function AssetFields({ assetKey, knowledge, saveButton, managementTenantId, disabled, onDirtyChange }, ref) {
  const { t } = useTranslation("companyBoards");
  const id = useId();
  const [context, setContext] = useState<Context | null>(null);
  const [topic, setTopic] = useState<string | null>(null);
  const [category, setCategory] = useState<string | null>(null);
  const [loadState, setLoadState] = useState<"loading" | "loaded" | "unavailable" | "failed">("loading");
  const [saveError, setSaveError] = useState<"failed" | "conflict" | null>(null);
  const [saving, setSaving] = useState(false);
  const [retry, setRetry] = useState(0);
  const selectLabels = useSelectLabels();
  const topicChanged = context && topic !== context.topic;
  const categoryChanged = context && knowledge && category !== context.knowledge_category_id;
  const dirty = Boolean(topicChanged || categoryChanged);
  useEffect(() => { onDirtyChange?.(dirty); }, [dirty, onDirtyChange]);
  // A metadata retry must never repeat a successful asset creation.
  const savedAsset = useRef<string | number | null>(null);
  useEffect(() => {
    let current = true;
    setLoadState("loading");
    readContext(assetKey, managementTenantId)
      .then(data => {
        if (!current) return;
        setContext(data);
        setTopic(data.topic);
        setCategory(data.knowledge_category_id ?? null);
        setLoadState("loaded");
      })
      .catch(error => {
        if (current) setLoadState(contextUnavailable(error) ? "unavailable" : "failed");
      });
    return () => { current = false; };
  }, [assetKey, managementTenantId, retry]);
  useImperativeHandle(ref, () => ({
    async persist(kind, saveAsset, onPartialSave) {
      setSaving(true);
      try {
        const ident = savedAsset.current ?? await saveAsset();
        if (dirty && context) {
          if (!assetKey) savedAsset.current = ident;
          const key = assetKey ?? kind + ":" + ident;
          try {
            const payload = {
              year: context.year,
              revision: context.revision,
              topic: topic ?? "",
              ...(categoryChanged && { knowledge_category_id: category }),
            };
            const scope = managementScopeConfig(managementTenantId);
            const config = onPartialSave ? { ...scope, showError: false } : scope;
            const result = await request.put<unknown, { revision: number }>(contextPath(key), payload, ...(config ? [config] : []));
            setContext({ ...context, revision: result.revision, topic, knowledge_category_id: category });
          } catch (error) {
            let failure = error;
            setSaveError(onPartialSave ? null : "failed");
            if (isApiError(error) && error.status_code === boardLedgerConflict) {
              try {
                const latest = await readContext(key, managementTenantId);
                setContext(latest);
                if (!topicChanged) setTopic(latest.topic);
                if (!categoryChanged) setCategory(latest.knowledge_category_id ?? null);
                setSaveError("conflict");
              } catch (refreshError) {
                if (!onPartialSave) showApiError(refreshError);
                if (contextUnavailable(refreshError)) failure = refreshError;
              }
            }
            const unavailable = contextUnavailable(failure);
            const rejected = isApiError(error) && error.kind === "business";
            onPartialSave?.(unavailable ? "unavailable" : rejected ? "failed" : "unconfirmed");
            if (!unavailable) throw error;
            setContext(null);
            setLoadState("unavailable");
          }
        }
        savedAsset.current = null;
        setSaveError(null);
        return ident;
      } finally {
        setSaving(false);
      }
    },
  }));
  if (loadState === "unavailable") return null;
  return <div className="grid min-w-0 gap-4">
      {loadState === "failed" && <p role="alert" className="text-sm text-destructive">{t("assetContext.loadFailed")}</p>}
      {saveError && <p role="alert" className="text-sm text-destructive">
        {t(saveError === "conflict" ? "assetContext.conflict" : assetKey ? "assetContext.editFailed" : "assetContext.saveFailed")}
      </p>}
      {!context && (loadState === "failed" ? <Button type="button" variant="outlined" size="small" onClick={() => setRetry(n => n + 1)}>{t("retry")}</Button>
        : <span role="status">{t("assetContext.loading")}</span>)}
      {context && <>
        <div className="grid gap-2">
          <label className="bisheng-label" htmlFor={id + "-topic"}>{t("assetContext.topic")}</label>
          <Select id={id + "-topic"} {...selectLabels} aria-label={t("assetContext.topic")}
            disabled={disabled || saving} allowClear={!context.default_topic}
            placeholder={t("assetContext.unassignedTopic")}
            value={topic} options={context.topics.map(option => ({ value: option.id, label: option.name }))}
            onChange={value => {
              setTopic(value === null ? null : String(value));
              setSaveError(null);
            }} />
        </div>
        {knowledge && <div className="grid gap-2">
          <label className="bisheng-label" htmlFor={id + "-category"}>{t("assetContext.category")}</label>
          <Select id={id + "-category"} {...selectLabels} disabled={disabled || saving} allowClear showSearch
            aria-label={t("assetContext.category")}
            placeholder={t(context.categories.length ? "assetContext.chooseCategory" : "assetContext.noCategories")}
            value={category}
            options={[
              ...context.categories.map(c => ({ value: c.id, label: c.name })),
              ...(context.knowledge_category_id && !context.categories.some(c => c.id === context.knowledge_category_id)
                ? [{value: context.knowledge_category_id, label: context.knowledge_category_name || context.knowledge_category_id, disabled: true}] : []),
            ]}
            onChange={value => {
              setCategory(value === null ? null : String(value));
              setSaveError(null);
            }}
          />
        </div>}
      </>}
      {dirty && saveButton && <div>{saveButton}</div>}
  </div>;
});

export function EditableAssetContext({ kind, id }: { kind: Kind; id: string }) {
  const form = useRef<AssetContextHandle>(null);
  const { t } = useTranslation("companyBoards");
  const [saving, setSaving] = useState(false);
  return <AssetContextFields ref={form} assetKey={kind + ":" + id} saveButton={
    <Button size="small" disabled={saving} onClick={async () => {
      setSaving(true);
      try { await form.current!.persist(kind, async () => id); }
      catch (error) { showApiError(error); }
      finally { setSaving(false); }
    }}>{t("save")}</Button>
  }/>;
}
