import { useEffect, useRef, useState, type ClipboardEvent } from 'react';
import { AttachmentImagePreview } from './AttachmentImagePreview';

export interface AssistantAttachment {
  kind: 'paste' | 'image' | 'document' | 'ocr';
  name: string;
  content: string;
}
export type PreparedAttachment = AssistantAttachment | { requires_choice: true; can_probe: boolean; can_ocr: boolean; message: string } | { error: string };
type Draft = { id: string; name: string; file?: File; value?: AssistantAttachment; error?: string; needsOcr?: boolean; canProbe?: boolean; choice?: string; lastOcr?: boolean; lastProbe?: boolean };
type Prepare = (file: File, ocr: boolean, checkVision: boolean) => Promise<PreparedAttachment>;
const accept = '.pdf,.docx,.pptx,.xlsx,.txt,.md,.csv,.json,.py,.js,.ts,.sql,.yaml,.yml,.log,.png,.jpeg,.jpg,.webp';
const MAX_ATTACHMENTS = 50;
const MAX_TEXT_CHARS = 120000;
const MAX_PASTE_CHARS = MAX_TEXT_CHARS - 1024;

export function assistantAttachments(payload: unknown, includeUnavailableImages = false): AssistantAttachment[] {
  if (!payload || typeof payload !== 'object' || !('assistant_attachments' in payload)) return [];
  const items = payload.assistant_attachments;
  if (!Array.isArray(items)) return [];
  return items.flatMap(item => {
    if (!item || typeof item.name !== 'string') return [];
    if (includeUnavailableImages && item.kind === 'image' && typeof item.content !== 'string') {
      return [{ kind: 'image', name: item.name, content: '' }];
    }
    return typeof item.content === 'string' && ['image', 'paste', 'document', 'ocr'].includes(item.kind) ? [item] : [];
  });
}

export type AttachmentText = (key: string) => string;
const inlineImage = /^data:image\/(png|jpeg|webp);base64,/i;
function imageLabels(t: AttachmentText) {
  return { preview: t('previewImage'), close: t('closePreview'), unavailable: t('imageUnavailable') };
}
function imageDescription(type: string, bytes: number) {
  const size = bytes < 1024 ? bytes + ' B' : bytes < 1024 * 1024
    ? Number((bytes / 1024).toFixed(1)) + ' KB' : Number((bytes / (1024 * 1024)).toFixed(1)) + ' MB';
  return type.toUpperCase() + ' · ' + size;
}
function storedImage(item?: AssistantAttachment) {
  if (item?.kind !== 'image') return undefined;
  const header = inlineImage.exec(item.content);
  if (!header || item.content.length <= header[0].length) return undefined;
  const padding = item.content.endsWith('==') ? 2 : item.content.endsWith('=') ? 1 : 0;
  return { url: item.content, description: imageDescription(header[1], Math.floor((item.content.length - header[0].length) * 3 / 4) - padding) };
}
export function AttachmentDetails({ item, t }: { item: AssistantAttachment; t: AttachmentText }) {
  if (item.kind === 'image') {
    const image = storedImage(item);
    return <AttachmentImagePreview name={item.name} url={image?.url} description={image?.description} labels={imageLabels(t)} />;
  }
  return <details className="assistant-attachment-detail">
    <summary>{item.name} · {item.content.length} {t('chars')}{item.kind === 'ocr' && ' · ' + t('ocrText')}</summary>
    <pre>{item.content}</pre>
  </details>;
}

function DraftCard({ item, t, load, remove }: { item: Draft; t: AttachmentText;
  load: (draft: Draft, ocr?: boolean, probe?: boolean) => Promise<void>; remove: () => void }) {
  const { file } = item;
  const localImage = file && (/^image\/(?:png|jpeg|webp|gif|bmp|avif)$/i.test(file.type) || (!file.type && /\.(?:png|jpe?g|webp|gif|bmp|avif)$/i.test(file.name))) ? file : undefined;
  const [url, setUrl] = useState<string>();
  useEffect(() => {
    if (!localImage || !URL.createObjectURL) return;
    const objectUrl = URL.createObjectURL(localImage);
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [localImage]);
  const image = storedImage(item.value);
  const isImage = !!localImage || item.value?.kind === 'image';
  const type = localImage?.type.split('/')[1] || item.name.split('.').pop() || t('image');
  const description = localImage ? imageDescription(type, localImage.size) : image?.description;
  const removeLabel = t('remove') + ' ' + item.name;
  return <div className={isImage ? 'assistant-attachment-image-card' : 'assistant-attachment-row'}
    data-composer-resource={isImage ? undefined : ''} tabIndex={isImage ? undefined : 0}>
    {isImage && <AttachmentImagePreview labels={imageLabels(t)} name={item.name} url={url || image?.url} description={description}
      remove={{ label: removeLabel, onClick: remove }} />}
    {item.value ? item.value.kind !== 'image' && <AttachmentDetails t={t} item={item.value} />
      : <span className="assistant-attachment-status" role="status">{!isImage && item.name + ' · '}{item.error || item.choice || t('reading')}</span>}
    {item.canProbe && <button type="button" title={t('probeTitle')} onClick={() => void load(item, false, true)}>{t('probe')}</button>}
    {item.needsOcr && <button type="button" onClick={() => void load(item, true)}>{t('ocr')}</button>}
    {item.error && <button type="button" onClick={() => void load(item, item.lastOcr, item.lastProbe)}>{t('retry')}</button>}
    {!isImage && <button type="button" data-composer-remove aria-label={removeLabel} onClick={remove}>{t('remove')}</button>}
  </div>;
}

export function useAssistantAttachments(scope: string | undefined, prepare: Prepare, t: AttachmentText) {
  const [drafts, setDrafts] = useState<Draft[]>([]);
  const [notice, setNotice] = useState('');
  const nextId = useRef(0);
  const picker = useRef<HTMLInputElement>(null);
  const active = useRef<Draft[]>([]);
  function update(fn: (prev: Draft[]) => Draft[]) {
    active.current = fn(active.current);
    setDrafts(active.current);
  }
  function clear() { update(() => []); setNotice(''); }
  useEffect(() => { clear(); }, [scope]);

  async function load(draft: Draft, ocr = false, checkVision = false) {
    const patch = (changes: Partial<Draft>) => update(items => items.map(item => item.id === draft.id ? { ...item, ...changes } : item));
    patch({ error: undefined, needsOcr: false, canProbe: false, choice: undefined, lastOcr: ocr, lastProbe: checkVision });
    try {
      const result = await prepare(draft.file!, ocr, checkVision);
      if ('error' in result) patch({ error: result.error });
      else if ('requires_choice' in result) patch({ needsOcr: result.can_ocr, canProbe: result.can_probe, choice: result.message });
      else if (result.content) patch({ value: result });
      else patch({ error: t('parseFailed') });
    } catch {
      patch({ error: t('uploadFailed') });
    }
  }
  function add(draft: Draft) {
    if (active.current.length >= MAX_ATTACHMENTS) { setNotice(t('countLimit')); return; }
    setNotice('');
    update(items => [...items, draft]);
    if (draft.file) void load(draft);
  }
  function files(list: File[]) {
    for (const file of list) add({ id: String(++nextId.current), name: file.name, file });
  }
  function onPaste(event: ClipboardEvent<HTMLTextAreaElement>) {
    const incoming = Array.from(event.clipboardData.items).filter(i => i.kind === 'file')
      .map(i => i.getAsFile()).filter((file): file is File => !!file);
    if (incoming.length) { event.preventDefault(); files(incoming); return; }
    const content = event.clipboardData.getData('text/plain');
    if (content.length < 1000 && content.split('\n').length < 12) return;
    event.preventDefault();
    if (content.length > MAX_PASTE_CHARS) { setNotice(t('pasteLimit')); return; }
    const name = t('pasteName');
    add({ id: String(++nextId.current), name, value: { kind: 'paste', name, content } });
  }
  function restore(items: AssistantAttachment[]) {
    update(() => items.map(value => ({ id: String(++nextId.current), name: value.name, value })));
    setNotice('');
  }
  const values = drafts.flatMap(draft => draft.value ? [draft.value] : []);
  function canSend(question: string) {
    if (active.current.some(draft => !draft.value)) return false;
    const length = active.current.reduce((n, draft) => n + (draft.value?.kind === 'image' ? 0 : draft.value!.content.length + draft.name.length + 8), question.length);
    if (length > MAX_TEXT_CHARS) { setNotice(t('totalLimit')); return false; }
    return true;
  }
  const controls = <>
    <input ref={picker} hidden multiple type="file" accept={accept} aria-label={t('pick')} onChange={e => {
      files(Array.from(e.currentTarget.files ?? [])); e.currentTarget.value = '';
    }} />
    {!!drafts.length && <div className="assistant-attachment-list">{drafts.map(item => <DraftCard key={item.id} item={item} load={load} t={t}
      remove={() => { update(items => items.filter(d => d.id !== item.id)); setNotice(''); }} />)}</div>}
    {notice && <div role="alert" className="assistant-attachment-notice">{notice}</div>}
  </>;
  return { controls, open: () => picker.current?.click(), files, onPaste, clear, restore, values, canSend,
    busy: drafts.some(item => !item.value), hasAttachments: !!drafts.length };
}
