import * as Dialog from '@radix-ui/react-dialog';
import { Outlined } from 'bisheng-icons';
import { useRef, useState } from 'react';
import { ContextResourceCard } from './ContextResourceCard';
import '../styles/message-layout.css';

interface ImagePreviewProps {
  url?: string;
  name: string;
  description?: string;
  remove?: { label: string; onClick: () => void };
  labels: { close: string; preview: string; unavailable: string };
}

export function AttachmentImagePreview({ url, name, description, remove, labels }: ImagePreviewProps) {
  const [failedUrl, setFailedUrl] = useState<string>();
  const [open, setOpen] = useState(false);
  const cardRef = useRef<HTMLDivElement>(null);
  const title = [name, description].filter(Boolean).join(' · ');
  const available = !!url && url !== failedUrl;
  const image = available ? <img alt={name} src={url} onError={() => setFailedUrl(url)} /> : null;
  const placeholder = <span role="status" title={title} className="bisheng-image-thumbnail--unavailable">
      {labels.unavailable}<span className="sr-only"> {name}</span>
    </span>;
  const actionLabel = labels.preview + ' ' + title;
  return <Dialog.Root open={open} onOpenChange={setOpen}>
    {remove ? <ContextResourceCard ref={cardRef} thumbnail label={name} description={description} title={title}
      icon={image || placeholder} actionLabel={available ? actionLabel : undefined} removeLabel={remove.label}
      onRemove={remove.onClick} onClick={available ? () => setOpen(true) : undefined} />
      : available ? <Dialog.Trigger asChild><button type="button" className="bisheng-image-thumbnail" title={title} aria-label={actionLabel}>
        {image}
      </button></Dialog.Trigger> : <span className="bisheng-image-thumbnail">{placeholder}</span>}
    {available && <Dialog.Portal>
      <Dialog.Overlay className="bisheng-image-overlay" />
      <Dialog.Content aria-describedby={undefined} className="bisheng-image-lightbox"
        onCloseAutoFocus={remove ? event => { event.preventDefault(); cardRef.current?.focus(); } : undefined}>
        <Dialog.Title className="sr-only">{labels.preview} · {name}</Dialog.Title>
        <img src={url} alt={name} />
        <Dialog.Close asChild><button type="button" aria-label={labels.close}><Outlined.Close size={20} /></button></Dialog.Close>
      </Dialog.Content>
    </Dialog.Portal>}
  </Dialog.Root>;
}
