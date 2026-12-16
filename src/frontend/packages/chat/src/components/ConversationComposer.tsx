import '../styles/message-layout.css';
import { handleComposerResourceKeyDown } from './composerResourceKeyboard';
import { Button, Textarea, Tooltip, cn } from '@bisheng/ui';
import { Outlined } from 'bisheng-icons';
import { useRef, useState, type ClipboardEventHandler, type CompositionEventHandler, type FormEventHandler, type ReactNode, type RefObject } from 'react';

interface ConversationComposerAppearance {
  root?: string;
  panel?: string;
  toolbar?: string;
  field?: string;
  editor?: string;
  hint?: string;
  rows?: number;
  attachButton?: string;
  sendButton?: string;
  stopButton?: string;
  attachIcon?: ReactNode;
  sendIcon?: ReactNode;
}

export interface ConversationComposerProps {
  inputRef: RefObject<HTMLTextAreaElement>;
  canExecute: boolean;
  inputDisabled?: boolean;
  busy?: boolean;
  hasAttachments?: boolean;
  attachmentDisabled?: boolean;
  showStop?: boolean;
  stopDisabled?: boolean;
  showRestart?: boolean;
  restartDisabled?: boolean;
  labels: { send: string; stop: string; restart: string; attach?: string };
  placeholder?: string;
  hint?: string;
  attachments?: ReactNode;
  voice?: ReactNode;
  overlay?: ReactNode;
  leadingActions?: ReactNode;
  appearance?: ConversationComposerAppearance;
  onSend: () => void | Promise<unknown>;
  onAttach?: () => void;
  onDropFiles?: (files: File[]) => void;
  onStop?: () => void | Promise<unknown>;
  onRestart?: () => void | Promise<unknown>;
  onInput?: FormEventHandler<HTMLTextAreaElement>;
  onPaste?: ClipboardEventHandler<HTMLTextAreaElement>;
  onCompositionStart?: CompositionEventHandler<HTMLTextAreaElement>;
  onCompositionEnd?: CompositionEventHandler<HTMLTextAreaElement>;
  onError?: (error: unknown) => void;
}
/** Client composer presentation; host owns drafts, uploads, voice and transport. */
export function ConversationComposer({ inputRef, canExecute, inputDisabled = false, busy = false, hasAttachments = false, attachmentDisabled = false,
  showStop, stopDisabled, showRestart, restartDisabled, labels, placeholder, hint, attachments, voice, overlay, leadingActions, appearance,
  onSend, onAttach, onDropFiles, onStop, onRestart, onInput, onPaste, onCompositionStart, onCompositionEnd, onError }: ConversationComposerProps) {
  const inFlight = useRef(false);
  const composing = useRef(false);
  const [pending, setPending] = useState(false);
  const [hasText, setHasText] = useState(false);
  const sendDisabled = !canExecute || inputDisabled || busy || pending || !!showStop;
  const handleSend = async () => {
    if (sendDisabled || inFlight.current || (!inputRef.current?.value.trim() && !hasAttachments)) return;
    inFlight.current = true; setPending(true);
    try { await onSend(); } catch (error) { onError?.(error); }
    finally { inFlight.current = false; setPending(false); setHasText(!!inputRef.current?.value.trim()); }
  };
  return <div className={cn('z-10 w-full shrink-0', appearance?.root ?? 'bisheng-composer-seat')}>
    <div className={appearance ? 'mx-auto w-full max-w-[800px] px-4 pt-1' : 'bisheng-composer-width'}>
      {overlay}
      <div className={cn('relative', appearance?.panel ?? 'bisheng-composer-shell')}
        data-has-attachments={hasAttachments || undefined}
        onKeyDownCapture={event => {
          if (hasAttachments) handleComposerResourceKeyDown(event, !canExecute || inputDisabled || attachmentDisabled || !!showStop, composing.current);
        }} onDragOver={event => {
          if (onDropFiles && Array.from(event.dataTransfer.types).includes('Files')) event.preventDefault();
        }} onDrop={event => {
          const files = Array.from(event.dataTransfer.files);
          if (!onDropFiles || !files.length) return;
          event.preventDefault();
          event.stopPropagation();
          if (canExecute && !inputDisabled && !attachmentDisabled && !showStop) onDropFiles(files);
        }}>
        {attachments}
        <Textarea id="bs-send-input" ref={inputRef} rows={appearance?.rows ?? 1}
          style={appearance && !appearance.editor ? { height: 56 } : undefined}
          disabled={!canExecute || inputDisabled}
          placeholder={placeholder} borderless
          className={appearance ? cn('w-full', appearance.field) : 'bisheng-composer-writing w-full'}
          textareaClassName={appearance
            ? cn('resize-none max-h-80 scrollbar-hide', appearance.editor ?? 'p-4 pr-10 text-md min-h-24')
            : 'bisheng-composer-editor resize-none scrollbar-hide'}
          onInput={event => {
            const input = event.currentTarget;
            setHasText(!!input.value.trim());
            input.style.height = 'auto';
            input.style.height = `${input.scrollHeight}px`;
            onInput?.(event);
          }}
          onPaste={onPaste}
          onCompositionStart={event => { composing.current = true; onCompositionStart?.(event); }}
          onCompositionEnd={event => { composing.current = false; onCompositionEnd?.(event); }}
          onKeyDown={event => {
            if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) { event.preventDefault(); void handleSend(); }
          }} />
        <div className={cn('flex items-center gap-2', appearance?.toolbar ?? 'bisheng-composer-toolbar')}>
          {leadingActions}
          {onAttach && labels.attach && <Tooltip content={labels.attach}><Button shape="circle" iconOnly color="default" variant="text" aria-label={labels.attach}
            className={appearance?.attachButton}
            disabled={!canExecute || inputDisabled || attachmentDisabled} onClick={() => { if (canExecute && !inputDisabled && !attachmentDisabled) onAttach(); }}>{appearance?.attachIcon ?? <Outlined.Attachment size={18} />}</Button></Tooltip>}
          {voice}
          {showStop ? <Tooltip content={labels.stop}><Button shape="circle" iconOnly aria-label={labels.stop}
            className={appearance ? appearance.stopButton : 'bisheng-composer-submit'}
            disabled={!canExecute || stopDisabled || !onStop} onClick={() => { if (canExecute && !stopDisabled) void onStop?.(); }}>
            <span className="size-3 bg-current rounded-[2px]" />
          </Button></Tooltip> : <Tooltip content={labels.send}><Button id="bs-send-btn" shape="circle" iconOnly aria-label={labels.send}
            className={appearance ? appearance.sendButton : 'bisheng-composer-submit'}
            disabled={sendDisabled || (!hasText && !hasAttachments)} onClick={() => void handleSend()}>
            {appearance?.sendIcon ?? <Outlined.Send size={18} />}
          </Button></Tooltip>}
        </div>
        {showRestart && onRestart && <div className="absolute w-full flex justify-center left-0 -top-14">
          <Button variant="filled" disabled={!canExecute || restartDisabled} onClick={() => { if (canExecute && !restartDisabled) void onRestart(); }}>
            <Outlined.Refresh size={16} />{labels.restart}
          </Button>
        </div>}
      </div>
      {hint && <p className={appearance
        ? cn('pt-2 pb-4 text-center', appearance.hint ?? 'text-sm text-gray-400')
        : 'pt-2 text-center text-sm text-text-3'}>{hint}</p>}
    </div>
  </div>;
}
