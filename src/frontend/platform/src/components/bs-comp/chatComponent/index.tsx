// @ts-strict-ignore
import ChatInput from "./ChatInput";
import MessagePanne from "./MessagePanne";

export default function ChatComponent({
    stop = false,
    debug = false,
    logo = '',
    clear = false,
    questions = [],
    form = false,
    useName,
    inputForm = null,
    guideWord,
    wsUrl,
    assistantId = undefined,
    onBeforSend,
    onClickClear,
    chat,
    loadMore,
    version
}) {

    return <div className="bisheng-chat-column relative flex min-h-0 h-full flex-col">
        <MessagePanne questions={questions} canExecute logo={logo} debug={debug} version={version} useName={useName} guideWord={guideWord} loadMore={loadMore} chat={chat}></MessagePanne>
        <ChatInput assistantId={assistantId} clear={clear} version={version} form={form} wsUrl={wsUrl} inputForm={inputForm} onBeforSend={onBeforSend} onClickClear={onClickClear}></ChatInput>
    </div>
};
