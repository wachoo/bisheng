import { Button, Tag, toast } from '@bisheng/ui';
import { useEffect, useRef, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import CardComponent from '@/components/bs-comp/cardComponent';
import AppAvator from '@/components/bs-comp/cardComponent/avatar';
import { bsConfirm } from '@/components/bs-ui/alertDialog/useConfirm';
import { changeRemoteDifyState, publishRemoteDify, type RemoteDifyState } from '@/controllers/API/remoteDify';
import { managementRequestScope } from '@/controllers/managementScope';
import { AppNumType, AppType } from '@/types/app';
import { AssetHealth } from '@/components/AssetHealth';

export interface RemoteDifyCardRow {
  id: string | number;
  name: string;
  description?: string;
  logo?: string;
  user_name?: string;
  app_state?: string;
  flow_type?: number;
}

interface RemoteDifyCardProps<T extends RemoteDifyCardRow> {
  item: T;
  canEdit: boolean;
  canPublish: boolean;
  canUnpublish: boolean;
  labelPanel: ReactNode;
  onEdit: () => void;
  onPermission?: (item: T) => void;
  onChanged: (state: RemoteDifyState) => void;
}

export function RemoteDifyCard<T extends RemoteDifyCardRow>({
  item, canEdit, canPublish, canUnpublish, labelPanel, onEdit, onPermission, onChanged,
}: RemoteDifyCardProps<T>) {
  const { t } = useTranslation();
  const appId = String(item.id);
  const lifetime = useRef<AbortController>();
  useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    const abort = () => controller.abort();
    window.addEventListener('bisheng:management-scope-changed', abort);
    return () => {
      window.removeEventListener('bisheng:management-scope-changed', abort);
      abort();
    };
  }, [appId]);
  const state = item.app_state;
  const online = state === 'online';
  const canSwitch = online ? canUnpublish : canPublish && (state === 'draft' || state === 'stopped');
  const canPublishUpdate = canPublish && !canEdit && (online || state === 'stopped');

  function handleStateAction(action: 'publish' | 'stop' | 'resume') {
    const signal = lifetime.current?.signal;
    const scope = managementRequestScope();
    const isCurrent = () => !signal?.aborted && (scope === null || scope === managementRequestScope());
    const confirmation = action === 'publish' && state === 'stopped' ? 'publishStaged'
      : action === 'publish' && state === 'online' ? 'publishUpdate'
      : action;
    bsConfirm({
      title: t(`remoteDify.${action}`),
      desc: t(`remoteDify.confirm.${confirmation}`, { name: item.name }),
      okTxt: t(`remoteDify.${action}`),
      signal,
      onOk: async (next) => {
        if (!isCurrent()) return;
        const { app_state } = action === 'publish'
          ? await publishRemoteDify(appId)
          : await changeRemoteDifyState(appId, action);
        if (!isCurrent()) return;
        next();
        onChanged(app_state);
        const success = action === 'publish' && app_state === 'stopped' ? 'publishStaged' : action;
        toast.show({ type: 'success', message: t(`remoteDify.done.${success}`) });
      },
    });
  }

  return (
    <CardComponent<T>
      id={item.id}
      data={item}
      type={AppType.REMOTE_DIFY}
      title={item.name}
      description={item.description ?? ''}
      logo={<div className="flex items-center gap-2">
        <AppAvator id={item.name} url={item.logo} flowType={AppNumType.REMOTE_DIFY} />
        {online && <AssetHealth assetKey={`app:${appId}`} />}
      </div>}
      user={item.user_name}
      edit={canEdit}
      checked={online}
      showSwitch={canSwitch}
      canSwitch={canSwitch}
      onCheckedChange={async (checked) => {
        const action = checked ? (state === 'draft' ? 'publish' : 'resume') : 'stop';
        handleStateAction(action);
        // The confirmed server response updates the row and drives the switch.
        return false;
      }}
      labelPannel={labelPanel}
      onPermission={onPermission}
      onClick={() => { if (canEdit) onEdit(); }}
      headSelecter={canPublishUpdate && (
        <Button size="small" variant="text" color="default" onClick={(event) => {
          event.stopPropagation();
          handleStateAction('publish');
        }}>
          {t('remoteDify.publish')}
        </Button>
      )}
      footer={(
        <span className="absolute bottom-0 right-0">
          <Tag size="small" color="brand">{t('remoteDify.typeName')}</Tag>
        </span>
      )}
    />
  );
}
