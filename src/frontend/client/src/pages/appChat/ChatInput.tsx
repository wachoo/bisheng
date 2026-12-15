// @ts-strict-ignore
import { useEffect, useMemo, useState, useRef } from "react";
import { useRecoilState, useRecoilValue } from "recoil";
import request from '~/api/request';
import { FLOW_TYPES } from '.';
import { ConversationComposer, useAssistantAttachments } from '@bisheng/chat';
import { Outlined } from "bisheng-icons";
import SpeechToTextComponent from "~/components/Voice/SpeechToText";
import { useRecordingAudioLoading } from "~/components/Voice/textToSpeechStore";
import { useVoiceModels } from "~/hooks/useVoice";
import { useLocalize } from "~/hooks";
import { useOptionalStandaloneChatContext } from "~/pages/standaloneChat/StandaloneChatContext";
import InputFiles from "./components/InputFiles";
import { bishengConfState, currentRunningState, currentChatState, chatIdState } from "./store/atoms";
import { useAreaText } from "./useAreaText";
import DragDropOverlay from "~/components/Chat/Input/Files/DragDropOverlay";
import { useFileDropAndPaste } from "./useFileDropAndPaste";
import "~/components/Chat/chat-surface.css";

const composerAppearance = {
    root: "app-chat-composer",
    panel: "dsh-chat-composer",
    toolbar: "dsh-composer-toolbar",
    field: "dsh-composer-writing",
    editor: "dsh-composer-editor",
    hint: "text-caption text-text-3",
    rows: 1,
    attachButton: "dsh-composer-add",
    sendButton: "dsh-composer-submit dsh-composer-send",
    stopButton: "dsh-composer-submit",
    attachIcon: <Outlined.Plus size={14} aria-hidden />,
    sendIcon: <Outlined.ArrowUp size={18} aria-hidden />,
};

export default function ChatInput({ readOnly, v }) {
    const standaloneChat = useOptionalStandaloneChatContext();
    const [bishengConfig] = useRecoilState(bishengConfState);
    const { inputDisabled, error: inputMsg, showUpload, showStop, showReRun } = useRecoilValue(currentRunningState);
    const chatState = useRecoilValue(currentChatState);

    const localize = useLocalize();
    const chatId = useRecoilValue(chatIdState);
    const assistantId = chatState?.flow?.flow_type === FLOW_TYPES.ASSISTANT && chatState.flow.runtime_driver === 'workstation' ? chatState.flow.id : undefined;
    const draft = useAssistantAttachments(assistantId ? assistantId + '/' + chatId : undefined, async (file, ocr, checkVision) => {
        const body = new FormData();
        body.append('file', file);
        body.append('ocr', String(ocr));
        body.append('check_vision', String(checkVision));
        const response = await request.postMultiPart('/api/v1/assistant/' + assistantId + '/chat-attachments', body);
        return response.data;
    }, key => localize('shared:app_chat.assistantFiles.' + key));
    const { accepts, inputRef, setChatFiles, handleRestart, handleSendClick, handleStopClick } = useAreaText(draft.restore, handleSubmit);
    const [fileUploading, setFileUploading] = useState(false);
    const [fileCount, setFileCount] = useState(0);
    const [audioOpening] = useRecordingAudioLoading();
    const { data: modelData } = useVoiceModels();
    const showVoice = modelData?.asr_model?.id;

    const inputFilesRef = useRef(null);

    function handleSubmit(suggestion = '') {
        if (readOnly || inputDisabled || showStop || fileUploading || audioOpening) return;
        if (assistantId && draft.hasAttachments) {
            const question = suggestion || inputRef.current?.value.trim() || localize('shared:app_chat.assistantFiles.prompt');
            if (!draft.canSend(question)) return;
            handleSendClick(question, draft.values);
            draft.clear();
        } else {
            handleSendClick(suggestion);
            setFileCount(0);
        }
    }

    // handle drop and paste
    const { isDragging, handlePaste } = useFileDropAndPaste({
        enabled: !assistantId && showUpload && !readOnly && !inputDisabled,
        onFilesReceived: (files) => {
            inputFilesRef.current?.upload(files);
        }
    });

    const placeholder = useMemo(() => {
        return inputDisabled ?
            (inputMsg.code ? localize(`api_errors.${inputMsg.code}`, { ...(inputMsg.data || {}), defaultValue: localize('api_errors.fallback') }) : ' ')
            : localize('com_ui_please_enter_question')
    }, [inputDisabled, inputMsg, localize]);

    useEffect(() => {
        inputDisabled && setTimeout(() => {
            inputRef.current?.focus()
        }, 60)
    }, [inputDisabled]);

    return <ConversationComposer appearance={standaloneChat ? undefined : composerAppearance}
        inputRef={inputRef} canExecute={!readOnly} inputDisabled={inputDisabled}
        busy={fileUploading || audioOpening || (!!assistantId && draft.busy)} hasAttachments={fileCount > 0 || (!!assistantId && draft.hasAttachments)} showStop={showStop}
        showRestart={showReRun && !inputMsg.code && !showStop}
        labels={{ attach: localize('shared:app_chat.attach'), send: localize('shared:app_chat.send'), stop: localize('com_ui_stop'), restart: localize('com_ui_restart') }}
        placeholder={placeholder} hint={bishengConfig?.dialog_tips}
        onSend={handleSubmit} onStop={handleStopClick} onRestart={handleRestart}
        onAttach={assistantId ? draft.open : showUpload ? () => inputFilesRef.current?.openPicker() : undefined} attachmentDisabled={audioOpening}
        onPaste={assistantId ? draft.onPaste : handlePaste} onDropFiles={assistantId ? draft.files : undefined}
        overlay={isDragging ? <DragDropOverlay /> : undefined}
        voice={showVoice ? <SpeechToTextComponent disabled={inputDisabled || readOnly || showStop} onChange={text => {
            if (inputRef.current) { inputRef.current.value += text; inputRef.current.dispatchEvent(new Event('input', { bubbles: true })); }
        }} /> : undefined}
        attachments={assistantId ? draft.controls : showUpload ? <InputFiles hideTrigger ref={inputFilesRef} v={v} showVoice={showVoice} accepts={accepts}
            disabled={readOnly || audioOpening || inputDisabled} size={bishengConfig?.uploaded_files_maximum_size || 50}
            onChange={files => {
                if (files === null) { setFileUploading(true); return; }
                setFileUploading(false); setFileCount(files.length); setChatFiles(files);
            }} /> : undefined} />;
}
