import { useCallback, useEffect, useRef, useState } from 'react';
import type { KnowledgeScopeNode, SelectedOrgKb } from '~/store/modeltype';
import { useActivate } from 'react-activation';
import { formatKnowledgeSelectionLabel } from './Input/composerKnowledge';
import type { SentComposerReference } from './Input/composerReferences';

/**
 * Module page to main chat handoff. A question typed into a module's ask bar — a
 * knowledge space, a channel article — is not answered in place any more: the bar parks
 * it here and routes to /c/new, and the chat view picks it up and sends it in a fresh
 * conversation. The exchange is then an ordinary conversation that shows up in the
 * workbench sidebar's 对话 list like any other, which is the point.
 *
 * What the question is ABOUT has to travel in a form the daily chat understands:
 *   - `space`       a knowledge space → mounted as the conversation's only knowledge source
 *   - `attachment`  anything the chat has no native handle for (an article) → uploaded as
 *                   a file on the first turn; the input sends once it has been parsed
 *
 * A module-level slot rather than router state: ChatView lives inside a KeepAlive cache,
 * where a re-activated tree does not reliably re-run its location-keyed effects, and the
 * slot can be read from both the location effect and the activation hook, whichever fires.
 */
export interface ChatAsk {
  text: string;
  /** Stable model ID chosen in the originating input. */
  modelId?: number;
  space?: { id: string; name: string; tag?: { id: number; name: string }; scopes?: KnowledgeScopeNode[] };
  /** Explicit multi-space or customized scope selection from the originating ask bar. */
  spaces?: SelectedOrgKb[];
  attachment?: File;
}

/** An ask whose attachment the chat input still has to upload before sending. */
export interface AttachmentAsk {
  /** Unique per ask — the input uses it to run each ask exactly once. */
  key: string;
  text: string;
  file: File;
}

/** The chat's knowledge selection as the store types it (`type` is a plain string there). */
type KbSelection = SelectedOrgKb;

let pendingAsk: ChatAsk | null = null;
let askSeq = 0;

export function parkChatAsk(ask: ChatAsk) {
  pendingAsk = ask;
}

interface UseChatAskHandoffParams {
  conversationId: string;
  /** Conversation currently bound to the send callback. */
  activeConversationId: string;
  /** Changes on every navigation — the usual wake-up call. */
  locationKey: string;
  selectedKbs: KbSelection[];
  setSelectedKbs: (next: KbSelection[]) => void;
  sendMessage: (text: string, files?: null, options?: { composerReferences: SentComposerReference[] }) => boolean | Promise<boolean>;
  /** Daily mode, model catalog and the fresh chat state are ready. */
  ready: boolean;
  selectedModelId: number;
  selectModel: (id: number) => boolean;
  onModelUnavailable: (ask: ChatAsk) => void;
  /** Runs as the ask is taken — the cached chat tab may still be in some other mode. */
  onTake?: () => void;
}

/**
 * ChatView side of the handoff. Returns the attachment ask (if any) for the landing
 * input to run, and the callback that retires it.
 */
export function useChatAskHandoff({
  conversationId,
  activeConversationId,
  locationKey,
  selectedKbs,
  setSelectedKbs,
  sendMessage,
  ready,
  selectedModelId,
  selectModel,
  onModelUnavailable,
  onTake,
}: UseChatAskHandoffParams) {
  const [mountedAsk, setMountedAsk] = useState<ChatAsk | null>(null);
  const submittedAskRef = useRef<ChatAsk | null>(null);
  const preparingAskRef = useRef<ChatAsk | null>(null);
  const [preparedAsk, setPreparedAsk] = useState<ChatAsk | null>(null);
  const [attachmentAsk, setAttachmentAsk] = useState<AttachmentAsk | null>(null);

  const takePendingAsk = useCallback(() => {
    // A fresh conversation owns the imported question.
    if (!pendingAsk || conversationId !== 'new' || activeConversationId !== 'new') return;
    const ask = pendingAsk;
    pendingAsk = null;
    preparingAskRef.current = null;
    setPreparedAsk(null);
    onTake?.();
    setMountedAsk(ask);
  }, [conversationId, activeConversationId, onTake]);

  useEffect(takePendingAsk, [takePendingAsk, locationKey]);
  useActivate(takePendingAsk);

  useEffect(() => {
    const ask = mountedAsk;
    if (!ask || submittedAskRef.current === ask) return;
    if (conversationId !== 'new' || activeConversationId !== 'new' || !ready) return;
    if (preparingAskRef.current !== ask) {
      // Claim preparation before publishing to external stores: their synchronous
      // subscribers can flush this effect again during the same commit.
      preparingAskRef.current = ask;
      const targetKbs: KbSelection[] = ask.spaces
        ? ask.spaces
        : ask.space
          ? [{ ...ask.space, type: 'space' }]
          : [];
      setSelectedKbs(targetKbs);
      if (ask.modelId !== undefined && !selectModel(ask.modelId)) {
        setMountedAsk(null);
        onModelUnavailable(ask);
        return;
      }
      // Preparation owns its render transition, including when both selections
      // already match and their setters preserve the existing state.
      setPreparedAsk(ask);
      return;
    }
    // A reentrant commit observes the claim and waits for preparation to finish.
    if (preparedAsk !== ask) return;
    if (ask.modelId !== undefined && selectedModelId !== ask.modelId) return;
    const expectedKbs: KbSelection[] = ask.spaces
      ? ask.spaces
      : ask.space
        ? [{ ...ask.space, type: 'space' }]
        : [];
    const mounted = selectedKbs.length === expectedKbs.length && expectedKbs.every((expected, index) => {
      const actual = selectedKbs[index];
      return actual.type === 'space'
        && String(actual.id) === String(expected.id)
        && actual.tag?.id === expected.tag?.id
        && JSON.stringify(actual.scopes ?? null) === JSON.stringify(expected.scopes ?? null);
    });
    if (!mounted) return;
    if (ask.attachment) {
      askSeq += 1;
      submittedAskRef.current = ask;
      setAttachmentAsk({ key: `ask-${askSeq}`, text: ask.text, file: ask.attachment });
      setMountedAsk(null);
    } else {
      // Claimed before the (possibly async) send resolves so a re-run cannot send it
      // twice; a rejected send stays staged until the sender accepts it.
      submittedAskRef.current = ask;
      let sent: boolean | Promise<boolean>;
      if (expectedKbs.length > 0) {
        const composerReferences: SentComposerReference[] = expectedKbs.flatMap((kb) => [
          { kind: 'space' as const, label: formatKnowledgeSelectionLabel(kb), offset: 0 },
          ...(kb.tag ? [{ kind: 'space' as const, label: `#${kb.tag.name}`, offset: 0, is_tag: true as const }] : []),
        ]);
        sent = sendMessage(ask.text, null, { composerReferences });
      } else {
        sent = sendMessage(ask.text);
      }
      void Promise.resolve(sent).then((accepted) => {
        if (submittedAskRef.current !== ask) return;
        if (accepted) setMountedAsk(null);
        else submittedAskRef.current = null;
      });
    }
  }, [mountedAsk, preparedAsk, conversationId, activeConversationId, ready, selectedModelId, selectModel, onModelUnavailable, selectedKbs, setSelectedKbs, sendMessage]);

  const retireAttachmentAsk = useCallback(() => setAttachmentAsk(null), []);

  // Read the parked ask during render, before the effect claims it. The next
  // render is covered by mountedAsk until sending is accepted. Attachment asks
  // keep the landing composer mounted because it owns their upload lifecycle.
  const incomingAsk = pendingAsk ?? mountedAsk;
  const isTextAskPending = conversationId === 'new' && !!incomingAsk && !incomingAsk.attachment;

  return { attachmentAsk, retireAttachmentAsk, isTextAskPending };
}
