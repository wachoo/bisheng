/**
 * KnowledgeAskBar — bottom bar of a knowledge space on every screen size. It takes the question:
 * sending hands it to the main chat (see ~/components/Chat/chatAskHandoff), which
 * opens a fresh conversation with the active space/folder scope mounted. The answer, and every
 * later turn, live on the 对话 page and in the workbench sidebar's conversation list — the space
 * page keeps no chat panel or history of its own.
 *
 * The current folder (or space at root) is displayed and used by default, and the user can
 * adjust the scope before sending via KnowledgeSpaceDialog.
 *
 * Parent contract is the dock's: render inside a `position: relative` container; the bar
 * is `absolute inset-x-0 bottom-0` and overlays the bottom of the file list.
 */
import { useCallback, useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Folder } from "lucide-react";
import { getSpaceTagsApi } from "~/api/knowledge";
import type { KnowledgeInputTag } from "./KnowledgeAiInput";
import { useNavigate } from "react-router-dom";
import { parkChatAsk } from "~/components/Chat/chatAskHandoff";
import { KnowledgeSpaceDialog } from "~/components/Chat/Input/KnowledgeSpaceDialog";
import { formatKnowledgeSelectionLabel } from "~/components/Chat/Input/composerKnowledge";
import type { KnowledgeItem } from "~/components/Chat/Input/knowledgeTypes";
import { useLocalize, useNewConvo } from "~/hooks";
import { useGetBsConfig } from "~/hooks/queries/endpoints/queries";
import { KnowledgeAiInput } from "./KnowledgeAiInput";
import desktopLayout from "../KnowledgeSpaceLayout.module.css";

const noop = () => undefined;

interface KnowledgeAskBarProps {
    spaceId: string;
    spaceName: string;
    currentFolderId?: string;
    currentPath?: Array<{ id?: string; name: string }>;
    /** Initial model inherited from the main chat. Picks belong to this draft. */
    modelValue?: number;
}

export function KnowledgeAskBar({
    spaceId,
    spaceName,
    currentFolderId,
    currentPath,
    modelValue,
}: KnowledgeAskBarProps) {
    const navigate = useNavigate();
    const localize = useLocalize();
    const { data: bsConfig } = useGetBsConfig();
    const { newConversation } = useNewConvo(0);
    const [selectedModelId, setSelectedModelId] = useState(modelValue);
    const [customSelection, setCustomSelection] = useState<KnowledgeItem[] | null>(null);
    const [pickerOpen, setPickerOpen] = useState(false);
    const model = bsConfig?.models?.find((option) => String(option.id) === String(selectedModelId));
    const handleModelChange = (value: string) => setSelectedModelId(Number(value));

    useEffect(() => {
        setCustomSelection(null);
    }, [spaceId, currentFolderId]);

    const defaultSelection = useMemo<KnowledgeItem[]>(() => {
        if (!currentFolderId) {
            return [{ id: spaceId, name: spaceName, type: "space" }];
        }
        const segments = (currentPath ?? []).map((item) => item.name).filter(Boolean);
        const folderName = segments[segments.length - 1] ?? currentFolderId;
        const folderPath = segments.length > 0 ? [spaceName, ...segments].join(" / ") : `${spaceName} / ${folderName}`;
        return [
            {
                id: spaceId,
                name: spaceName,
                type: "space",
                scopes: [{ type: "folder", nodeId: currentFolderId, name: folderName, path: folderPath }],
            },
        ];
    }, [spaceId, spaceName, currentFolderId, currentPath]);

    const activeSelection = customSelection ?? defaultSelection;
    const scopeSummary = useMemo(() => {
        if (activeSelection.length === 0) return localize("com_knowledge.no_scope_selected");
        if (activeSelection.length === 1) return formatKnowledgeSelectionLabel(activeSelection[0]);
        return localize("dshChat.selectedKnowledge", { count: activeSelection.length });
    }, [activeSelection, localize]);

    const { data: tags = [], isFetching, isError, refetch } = useQuery({
        queryKey: ["spaceTags", spaceId],
        queryFn: () => getSpaceTagsApi(spaceId),
        enabled: !!spaceId,
        retry: false,
    });
    const refreshTags = useCallback(() => { void refetch(); }, [refetch]);
    const handleSend = (text: string, _files?: unknown[] | null, tag?: KnowledgeInputTag) => {
        const question = text.trim();
        if (!question || !model) return;
        if (customSelection !== null) {
            const spaces = customSelection.map((item) =>
                tag && item.id === spaceId ? { ...item, tag } : item,
            );
            parkChatAsk({ text: question, modelId: Number(model.id), spaces });
        } else {
            const defaultScope = defaultSelection[0];
            parkChatAsk({
                text: question,
                modelId: Number(model.id),
                space: {
                    id: spaceId,
                    name: spaceName,
                    ...(defaultScope?.scopes ? { scopes: defaultScope.scopes } : {}),
                    ...(tag ? { tag } : {}),
                },
            });
        }
        // Same pair the 新建对话 entry uses to land on an empty conversation.
        newConversation();
        navigate("/c/new");
    };

    return (
        <div className={`${desktopLayout.dock} pointer-events-none absolute inset-x-0 bottom-0 z-40 flex flex-col bg-gradient-to-b from-white/0 to-white px-4 pb-[max(16px,env(safe-area-inset-bottom))] pt-10`}>
            <div className="pointer-events-auto relative mx-auto flex w-full max-w-[800px] flex-col gap-1.5">
                <div className="flex items-center justify-between gap-2 px-1">
                    <button
                        type="button"
                        onClick={() => setPickerOpen(true)}
                        aria-label={localize("com_knowledge.adjust_ask_scope")}
                        className="inline-flex max-w-full items-center gap-1.5 rounded-full border border-border-base bg-white px-2.5 py-1 text-caption text-text-2 hover:bg-fill-2"
                    >
                        <Folder size={13} className="shrink-0 text-text-3" aria-hidden />
                        <span className="truncate">{localize("com_knowledge.ask_scope_label", { scope: scopeSummary })}</span>
                        <span className="shrink-0 text-blue-500">{localize("com_knowledge.adjust_ask_scope")}</span>
                    </button>
                </div>
                <KnowledgeAiInput
                    key={spaceId}
                    availableTags={tags}
                    tagsLoading={isFetching}
                    tagsError={isError}
                    onTagPickerOpen={refreshTags}
                    onRetryTags={refreshTags}
                    modelOptions={bsConfig?.models}
                    modelValue={selectedModelId}
                    onModelChange={handleModelChange}
                    onModelAutoChange={handleModelChange}
                    isStreaming={false}
                    disabled={!bsConfig?.models?.length}
                    onSend={handleSend}
                    onStop={noop}
                    variant="box"
                    placeholder={localize("com_knowledge.ask_bar_placeholder")}
                />
                {pickerOpen && (
                    <KnowledgeSpaceDialog
                        value={activeSelection}
                        onConfirm={(next) => setCustomSelection(next.filter((item) => item.type === "space"))}
                        onClose={() => setPickerOpen(false)}
                    />
                )}
            </div>
        </div>
    );
}
