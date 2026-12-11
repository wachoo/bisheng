import { Select } from "@bisheng/ui";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useSelectLabels } from "@/components/bs-comp/formFields/useSelectLabels";
import { AssetDepartmentSetting, useAssetDepartmentPermission } from "@/pages/CompanyBoards/AssetDepartment";

export interface SavedTool {
    id: number;
    name: string;
}

interface ToolDepartmentSettingsProps {
    tools: SavedTool[];
}

export function ToolDepartmentSettings({ tools }: ToolDepartmentSettingsProps) {
    const { t } = useTranslation();
    const selectLabels = useSelectLabels();
    const canAssign = useAssetDepartmentPermission();
    const [selectedId, setSelectedId] = useState<number>();
    const selected = tools.find(tool => tool.id === selectedId) ?? tools[0];

    if (!canAssign || !selected) return null;

    return (
        <section className="space-y-2">
            {tools.length > 1 && (
                <div>
                    <p className="bisheng-label mb-2">{t("tools.assetDepartmentTool")}</p>
                    <Select
                        {...selectLabels}
                        aria-label={t("tools.assetDepartmentTool")}
                        options={tools.map(tool => ({ value: tool.id, label: tool.name }))}
                        value={selected.id}
                        onChange={value => { if (typeof value === "number") setSelectedId(value); }}
                    />
                </div>
            )}
            <AssetDepartmentSetting assetId={`tool:${selected.id}`} assetName={selected.name} />
        </section>
    );
}
