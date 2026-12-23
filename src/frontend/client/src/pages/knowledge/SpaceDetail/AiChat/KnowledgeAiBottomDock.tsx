import { useRecoilValue } from "recoil";
import store from "~/store";
import { KnowledgeAskBar } from "./KnowledgeAskBar";

interface KnowledgeAiBottomDockProps {
    spaceId: string;
    spaceName: string;
    currentFolderId?: string;
    currentPath?: Array<{ id?: string; name: string }>;
}

/** All layouts hand questions to the main chat and its global conversation list. */
export function KnowledgeAiBottomDock({ spaceId, spaceName, currentFolderId, currentPath }: KnowledgeAiBottomDockProps) {
    const chatModel = useRecoilValue(store.chatModel);
    return (
        <KnowledgeAskBar
            spaceId={spaceId}
            spaceName={spaceName}
            currentFolderId={currentFolderId}
            currentPath={currentPath}
            modelValue={chatModel.id}
        />
    );
}
