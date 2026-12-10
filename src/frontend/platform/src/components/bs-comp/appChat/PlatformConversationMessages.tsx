import { ConversationMessages, ConversationAttachments, CopyMessageAction } from '@bisheng/chat';
import { asRecord, parsePayload, describeRun, isMemoryRun, maskMemoryRuns, memoryStepLabel, createRunLabels, displayText, messagesForPresentation, selectQaPair, splitMessageContent, type ChatMessage, type ChatMode } from '@bisheng/chat/core';
import { resolveUserAvatarUrl } from '@bisheng/identity';
import { useContext, useEffect, useRef, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { hideStreamingCitations } from '@bisheng/chat/citations';
import type { CitationReferencesDesktopPayload } from '@bisheng/chat/citation-views';
import { useCitationMediaQuery } from '../chatComponent/useCitationMediaQuery';
import { useTranslation } from 'react-i18next';
import { Button, UserAvatar } from '@bisheng/ui';
import { FlagIcon } from '@/components/bs-icons';
import { userContext } from '@/contexts/userContext';
import type { User } from '@/types/api/user';
import { copyText } from '@/utils';
import { PlatformChatMarkdown } from './PlatformChatMarkdown';
import { checkSassUrl } from '@/components/bs-comp/FileView';
import { downloadFile } from '@/util/utils';
import { PlatformVoiceAction } from './PlatformVoiceAction';
import CitationReferencesDrawer from '../chatComponent/CitationReferencesDrawer';
import { normalizeCitationItems } from '../chatComponent/citationUtils';
import SourceEntry from '../chatComponent/SourceEntry';
import ResouceModal from '@/pages/ChatAppPage/components/ResouceModal';

interface PlatformConversationMessagesProps {
    mode: ChatMode;
    sessionKey: string;
    messages: readonly unknown[];
    canExecute: boolean;
    running?: boolean;
    assistantTimeline?: boolean;
    canAnnotate: boolean;
    logo?: ReactNode;
    title?: string;
    runCatalog?: unknown;
    userName?: string;
    version?: string;
    onMarkClick?: (kind: 'question' | 'answer', sourceMessageId: string, qa: { q: string; a: string }) => void;
    onChoice?: (message: ChatMessage, value: string) => void | Promise<void>;
}
/** Authenticated host operations surround the same client-based message renderer. */
export function PlatformConversationMessages({ mode, sessionKey, messages: rows, canExecute, running = false, assistantTimeline = false, canAnnotate, logo, title = '', runCatalog, userName = '', version, onMarkClick, onChoice }: PlatformConversationMessagesProps) {
    const { t } = useTranslation(['bs', 'shared']);
    const [citationPanel, setCitationPanel] = useState<CitationReferencesDesktopPayload | null>(null);
    const narrow = useCitationMediaQuery('(max-width:768px)');
    const openPanel = mode === 'assistant' && !narrow ? setCitationPanel : undefined;
    useEffect(() => { setCitationPanel(null); }, [sessionKey, narrow]);
    const { user }: { user: Partial<User> | null } = useContext(userContext);
    // F132 (AC-09): a memory run shows what it did (op, result, count), never the memory text
    const messages = maskMemoryRuns(messagesForPresentation(rows, { mode, sessionKey }), step => memoryStepLabel(step, (key, options) => String(t(key, options))));
    const sourceRef = useRef<{ openModal: (value: { chatId: string; messageId?: string; message: string }) => void }>(null);
    const readAuthor = (message: ChatMessage) => {
        const currentUser = canExecute && user?.user_id && Number(message.raw.user_id) === user.user_id ? user : null;
        return {
            name: displayText(message.raw.user_name) || currentUser?.user_name || userName,
            avatar: typeof message.raw.user_avatar === 'string' ? message.raw.user_avatar : currentUser?.avatar,
        };
    };
    const handleMark = (message: ChatMessage) => {
        if (!canAnnotate || !message.sourceMessageId) return;
        const pair = selectQaPair(messages, message.key);
        if (pair) onMarkClick?.(message.kind === 'user' ? 'question' : 'answer', message.sourceMessageId, { q: pair.question, a: pair.answer });
    };
    return <>
        <ConversationMessages messages={messages} assistantTimeline={assistantTimeline} running={running} canExecute={canExecute} onChoice={onChoice}
            labels={{ attachmentText: key => t('shared:app_chat.assistantFiles.' + key), confirm: t('chat.confirm'), confirmed: t('chat.confirmed'), thinking: t('flow:thinking'), completed: t('flow:thoughtCompleted'),
                deepThinking: t('shared:app_chat.timeline.deepThinking'),
                deepThought: t('shared:app_chat.timeline.deepThought'),
                reasoningContent: t('shared:app_chat.timeline.reasoningContent'),
                toolInput: t('shared:app_chat.timeline.toolInput'),
                knowledge: t('shared:app_chat.timeline.knowledge'),
                knowledgeResults: count => t('shared:app_chat.timeline.knowledgeResults', { count }),
                toolResult: t('shared:app_chat.timeline.toolResult'),
                toolError: t('shared:app_chat.timeline.toolError'),
                tool: t('shared:app_chat.timeline.tool'),
                stopped: t('shared:app_chat.timeline.stopped'),
            }}
            slots={{
                runPresentation: message => isMemoryRun(message) ? { title: message.text, unavailable: false } : describeRun(message, runCatalog, createRunLabels(key => String(t(key)))),
                runDetail: message => isMemoryRun(message) ? t('memory.contentHidden') : undefined,
                title: message => message.kind === 'user' ? readAuthor(message).name : title,
                avatar: message => {
                    if (message.kind !== 'user') return logo;
                    const { name, avatar } = readAuthor(message);
                    return <UserAvatar className="size-6" fallbackClassName="text-xs" name={name}
                        src={resolveUserAvatarUrl(avatar, __APP_ENV__.BASE_URL)} />;
                },
                content: (text, message) => {
                    if (['divider', 'separator'].includes(message.category)) return text || t('chat.roundOver');
                    const { referenceText, webContent } = splitMessageContent(text);
                    return <PlatformChatMarkdown assistantOutputLinks={assistantTimeline && message.kind === 'answer'}
                        messageId={message.sourceMessageId ?? message.key} onOpenCitationPanel={openPanel} content={mode === 'assistant' && !message.final ? hideStreamingCitations(referenceText) : referenceText} citations={normalizeCitationItems(message.raw)?.map(detail => ({ ...detail, type: detail.type ?? '' }))} webContent={webContent} />;
                },
                attachments: message => <ConversationAttachments files={message.files} services={{ resolveUrl: checkSassUrl,
                    onDownload: file => downloadFile(checkSassUrl(file.url), file.name),
                    labels: { download: t('shared:app_chat.attachment_download'), unavailable: t('shared:app_chat.attachment_unavailable'), close: t('shared:app_chat.close'), preview: t('shared:app_chat.image_preview') },
                }} />,
                footer: (message, contentRef) => {
                    const id = message.sourceMessageId;
                    if (message.category === 'guide_word') return canExecute ? <PlatformVoiceAction id={id ?? message.key} text={message.text} /> : null;
                    if (message.kind === 'form' || message.kind === 'choice') return <PlatformVoiceAction id={id ?? message.key} text={message.text} />;
                    if (message.kind === 'user') return <div className="bisheng-message-actions">
                        <CopyMessageAction label={t('shared:app_chat.copy')} copiedLabel={t('shared:app_chat.copied')} onCopy={() => copyText(message.text)} />
                        {canAnnotate && id && <Button size="small" variant="solid" color="primary" onClick={() => handleMark(message)}><FlagIcon className="size-3.5" />{t('addSimilarQuestion')}</Button>}
                    </div>;
                    const { referenceText, webContent } = splitMessageContent(message.text);
                    return <div className="bisheng-message-actions">
                        <CopyMessageAction label={t('shared:app_chat.copy')} copiedLabel={t('shared:app_chat.copied')} onCopy={() => copyText(contentRef.current ?? referenceText)} />
                        {canAnnotate && id && message.kind === 'answer' && message.text.trim() && <Button size="small" variant="solid" color="primary" onClick={() => handleMark(message)}><FlagIcon className="size-3.5" />{t('addQa')}</Button>}
                        {mode === 'assistant' && version !== 'v2' && <PlatformVoiceAction id={id ?? message.key} text={referenceText} />}
                        <CitationReferencesDrawer content={referenceText} webContent={webContent} citations={normalizeCitationItems(message.raw)}
                            messageId={id ?? message.key} desktopMode={openPanel ? 'inline-panel' : 'overlay'}
                            onDesktopOpen={openPanel} open={citationPanel?.messageId === (id ?? message.key)} allowRemoteCitationResolve />
                        <SourceEntry extra={asRecord(parsePayload(message.raw.extra))} end={message.final} source={message.raw.source} onSource={() => sourceRef.current?.openModal({ chatId: sessionKey, messageId: id, message: referenceText })} />
                    </div>;
                },
            }} />
        {citationPanel && openPanel && createPortal(
            <aside data-citation-popover-surface className="fixed inset-y-0 right-0 z-[130] w-[min(480px,100vw)] bg-background shadow-lg">
                <CitationReferencesDrawer {...citationPanel} allowRemoteCitationResolve panelOnly desktopMode="inline-panel"
                    open onOpenChange={open => { if (!open) setCitationPanel(null); }} />
            </aside>, document.body)}
        <ResouceModal ref={sourceRef} />
    </>;
}
