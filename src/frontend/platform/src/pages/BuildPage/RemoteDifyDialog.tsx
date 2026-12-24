import { Button, Input, Tag, Textarea, toast } from '@bisheng/ui';
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useTranslation } from 'react-i18next';
import AppAvator from '@/components/bs-comp/cardComponent/avatar';
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/bs-ui/dialog';
import Avator from '@/components/bs-ui/input/avator';
import {
  createRemoteDify, getRemoteDify, previewRemoteLink, publishRemoteDify, updateRemoteDify, withdrawRemoteDify,
  type RemoteDifyDetail, type RemoteDifyDraft,
} from '@/controllers/API/remoteDify';
import { managementRequestScope } from '@/controllers/managementScope';
import { showApiError } from '@/controllers/request';
import { uploadFileWithProgress } from '@/modals/UploadModal/upload';
import { AssetDepartmentSetting } from '@/pages/CompanyBoards/AssetDepartment';
import { AppNumType } from '@/types/app';
import { AssetHealth } from '@/components/AssetHealth';

interface RemoteDifyDialogProps {
  appId?: string;
  canPublish: boolean;
  onClose: () => void;
  onChange: () => void;
}

const emptyDraft: RemoteDifyDraft = { name: '', description: '', logo: null, webapp_url: '' };
const activeApprovalStatuses = ['pending', 'approved', 'executing', 'exception', 'execute_failed'];
const closedApprovalStatuses = ['executed', 'rejected', 'withdrawn', 'cancelled'];

function draftFromDetail(detail: RemoteDifyDetail): RemoteDifyDraft {
  return {
    name: detail.name,
    description: detail.description ?? '',
    logo: detail.logo || null,
    webapp_url: detail.draft_url,
  };
}

function RemoteLinkPreview({ url }: { url: string }) {
  const { t } = useTranslation();
  const [mode, setMode] = useState<'embed' | 'redirect' | 'invalid' | null>(null);
  useEffect(() => {
    if (!url) return;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const result = await previewRemoteLink(url, controller.signal);
        if (!controller.signal.aborted) setMode(result.open_mode);
      } catch {
        if (!controller.signal.aborted) setMode('invalid');
      }
    }, 350);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [url]);
  if (!mode) return null;
  const studio = mode === 'redirect' && /\/app\/[^/?#]+\/(workflow|configuration)(?:[/?#]|$)/.test(url);
  return (
    <p role="status" className="text-body-sm text-text-2">
      {t(`remoteDify.preview.${studio ? 'studio' : mode}`)}
    </p>
  );
}

export function RemoteDifyDialog({ appId, canPublish, onClose, onChange }: RemoteDifyDialogProps) {
  const { t } = useTranslation();
  const [detail, setDetail] = useState<RemoteDifyDetail | null>(null);
  const [draft, setDraft] = useState<RemoteDifyDraft>(emptyDraft);
  const [loadError, setLoadError] = useState(false);
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [operation, setOperation] = useState<'upload' | 'save' | 'publish' | 'withdraw' | null>(null);
  const [logoPreview, setLogoPreview] = useState<string | null>(null);
  const pending = useRef(false);
  const lifetime = useRef<AbortController>();

  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    if (appId) {
      void getRemoteDify(appId, controller.signal).then((data) => {
        if (controller.signal.aborted) return;
        setDetail(data);
        setDraft(draftFromDetail(data));
      }).catch(() => {
        if (!controller.signal.aborted) setLoadError(true);
      });
    }
    return () => controller.abort();
  }, [appId, loadAttempt]);

  const approval = detail?.publish_status;
  const pendingApproval = approval && !closedApprovalStatuses.includes(approval.approval_status) ? approval : null;
  const busy = operation !== null;
  const workingDraft = {
    name: draft.name.trim(),
    description: draft.description.trim(),
    logo: draft.logo,
    webapp_url: draft.webapp_url.trim(),
  };
  const saved = detail && draftFromDetail(detail);
  const dirty = !saved || (
    saved.name !== workingDraft.name ||
    saved.description !== workingDraft.description ||
    saved.logo !== workingDraft.logo ||
    saved.webapp_url !== workingDraft.webapp_url
  );
  const canPublishDraft = canPublish && !pendingApproval && detail?.app_state !== 'deleted';
  const canWithdraw = canPublish && pendingApproval?.is_applicant && pendingApproval.approval_status === 'pending';

  async function handleOperation(
    kind: 'save' | 'publish' | 'withdraw',
    action: () => Promise<Partial<RemoteDifyDetail> | undefined>,
  ) {
    if (pending.current) return;
    const controller = lifetime.current;
    const scope = managementRequestScope();
    const isCurrent = () => !controller?.signal.aborted && (scope === null || scope === managementRequestScope());
    pending.current = true;
    setOperation(kind);
    try {
      const update = await action();
      if (!isCurrent()) return;
      onChange();
      const success = kind === 'publish' && update?.app_state === 'stopped' ? 'publishStaged' : kind;
      toast.show({ type: 'success', message: t(`remoteDify.done.${success}`) });
      if (!appId) {
        onClose();
        return;
      }
      if (update) setDetail((previous) => previous && { ...previous, ...update });
      const refreshed = await getRemoteDify(appId, controller?.signal);
      if (!isCurrent()) return;
      setDetail(refreshed);
      if (kind === 'save') setDraft(draftFromDetail(refreshed));
    } catch (error) {
      if (isCurrent()) showApiError(error);
    } finally {
      pending.current = false;
      if (isCurrent()) setOperation(null);
    }
  }

  async function handleLogoChange(file: File | null) {
    if (pending.current) return;
    if (!file) {
      setDraft((previous) => ({ ...previous, logo: null }));
      setLogoPreview(null);
      return;
    }
    const signal = lifetime.current?.signal;
    const scope = managementRequestScope();
    const isCurrent = () => !signal?.aborted && (scope === null || scope === managementRequestScope());
    pending.current = true;
    setOperation('upload');
    try {
      const result = await uploadFileWithProgress(file, () => undefined, 'icon');
      if (!isCurrent()) return;
      if (!result?.relative_path) {
        toast.show({ type: 'error', message: t('chat.fileUploadFailed', { name: file.name }) });
        return;
      }
      setDraft((previous) => ({ ...previous, logo: result.relative_path }));
      setLogoPreview(result.file_path || null);
    } catch (error) {
      if (isCurrent()) showApiError(error);
    } finally {
      pending.current = false;
      if (isCurrent()) setOperation(null);
    }
  }

  function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!workingDraft.name || !workingDraft.webapp_url) return;
    void handleOperation('save', async () => {
      if (appId) {
        await updateRemoteDify(appId, workingDraft);
        return { name: workingDraft.name, description: workingDraft.description, logo: workingDraft.logo, draft_url: workingDraft.webapp_url };
      }
      await createRemoteDify(workingDraft);
      return undefined;
    });
  }

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !pending.current) onClose(); }}>
      <DialogContent className="max-h-[90dvh] max-w-xl overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t(appId ? 'remoteDify.editTitle' : 'remoteDify.createTitle')}</DialogTitle>
          <DialogDescription>{t('remoteDify.urlHint')}</DialogDescription>
        </DialogHeader>
        {appId && !detail ? (
          <div className="grid justify-items-start gap-3 py-4 text-body">
            <p role={loadError ? 'alert' : 'status'}>{t(loadError ? 'remoteDify.loadFailed' : 'loading')}</p>
            {loadError && (
              <Button color="default" variant="outlined" onClick={() => {
                setLoadError(false);
                setLoadAttempt((value) => value + 1);
              }}>{t('remoteDify.refresh')}</Button>
            )}
          </div>
        ) : (
          <form className="grid gap-4" onSubmit={handleSave}>
            <fieldset className="grid gap-4" disabled={busy}>
              <div className="grid gap-1 text-body">
                <span>{t('remoteDify.logo')}</span>
                <div className="flex items-center gap-2">
                  <Avator
                    className="w-fit"
                    label={t('remoteDify.uploadLogo')}
                    value={draft.logo ? __APP_ENV__.BASE_URL + (logoPreview || draft.logo) : undefined}
                    disabled={busy}
                    onChange={(file) => void handleLogoChange(file)}
                  >
                    <AppAvator flowType={AppNumType.REMOTE_DIFY} className="size-8" />
                  </Avator>
                  {draft.logo && (
                    <Button type="button" color="default" variant="text" onClick={() => void handleLogoChange(null)}>
                      {t('remoteDify.removeLogo')}
                    </Button>
                  )}
                  {operation === 'upload' && <span role="status">{t('remoteDify.uploadingLogo')}</span>}
                </div>
              </div>
              <label className="grid gap-1 text-body">
                {t('remoteDify.name')}
                <Input required value={draft.name} maxLength={50}
                  onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
              </label>
              <label className="grid gap-1 text-body">
                {t('remoteDify.description')}
                <Textarea value={draft.description} maxLength={1000}
                  onChange={(event) => setDraft({ ...draft, description: event.target.value })} />
              </label>
              <label className="grid gap-1 text-body">
                {t('remoteDify.draftUrl')}
                <Input required type="url" value={draft.webapp_url} maxLength={2048}
                  placeholder={t('remoteDify.urlExample')}
                  onChange={(event) => setDraft({ ...draft, webapp_url: event.target.value })} />
              </label>
              <RemoteLinkPreview key={workingDraft.webapp_url} url={workingDraft.webapp_url} />
            </fieldset>
            {appId && detail && <AssetDepartmentSetting assetId={`app:${appId}`} assetName={detail.name} />}
            {appId && detail?.app_state === 'online' && <AssetHealth assetKey={`app:${appId}`} />}
            {detail && (
              <dl className="grid gap-2 text-body-sm">
                <div className="grid gap-1">
                  <dt className="text-text-3">{t('remoteDify.effectiveUrl')}</dt>
                  <dd className="break-all">{detail.effective_url || t('remoteDify.noEffectiveUrl')}</dd>
                </div>
                {pendingApproval && (
                  <div className="flex items-center gap-2">
                    <dt className="text-text-3">{t('remoteDify.approvalTitle')}</dt>
                    <dd>
                      <Tag size="small">
                        {t(`remoteDify.approval.${activeApprovalStatuses.includes(pendingApproval.approval_status) ? pendingApproval.approval_status : 'unknown'}`)}
                      </Tag>
                    </dd>
                  </div>
                )}
                {detail.staged_release_id && (
                  <div className="flex items-center gap-2">
                    <dt className="text-text-3">{t('remoteDify.nextOpen')}</dt>
                    <dd>{t('remoteDify.staged')}</dd>
                  </div>
                )}
              </dl>
            )}
            <DialogFooter>
              <Button type="button" variant="outlined" color="default" disabled={busy} onClick={onClose}>
                {t('cancel')}
              </Button>
              {appId && pendingApproval && canWithdraw && (
                <Button type="button" variant="outlined" color="default" disabled={busy} loading={operation === 'withdraw'}
                  onClick={() => void handleOperation('withdraw', async () => {
                    await withdrawRemoteDify(appId, pendingApproval.approval_instance_id);
                    return { publish_status: null };
                  })}>
                  {t('remoteDify.withdraw')}
                </Button>
              )}
              {appId && canPublishDraft && (
                <Button type="button" variant="outlined" disabled={busy || dirty} loading={operation === 'publish'}
                  onClick={() => void handleOperation('publish', async () => {
                    const release = await publishRemoteDify(appId);
                    return { ...release, publish_status: null };
                  })}>
                  {t('remoteDify.publish')}
                </Button>
              )}
              <Button type="submit" loading={operation === 'save'} disabled={busy || !dirty}>
                {t(appId ? 'remoteDify.save' : 'remoteDify.create')}
              </Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
