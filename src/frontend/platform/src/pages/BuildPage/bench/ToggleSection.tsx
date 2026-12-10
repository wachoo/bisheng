import { Switch } from "@bisheng/ui";
// src/features/chat-config/components/ToggleSection.tsx
import { useId, type ReactNode } from "react";

export const ToggleSection = ({
    title,
    switchLabel,
    enabled,
    onToggle,
    children,
    extra,
}: {
    title: string;
    switchLabel?: string;
    enabled: boolean;
    onToggle: (enabled: boolean) => void;
    children: ReactNode;
    extra?: ReactNode; // Optional prop
}) => {
    const switchId = useId();

    return (
        <div className="mb-6">
            <div className="flex items-center mb-2">
                <p className="text-lg font-bold flex items-center">
                    <span>{title}</span>
                </p>
                <div className="flex items-center gap-2 ml-2">
                    {switchLabel && <label htmlFor={switchId} className="text-sm text-muted-foreground">{switchLabel}</label>}
                    <Switch id={switchId} aria-label={switchLabel ?? title} checked={enabled} onCheckedChange={onToggle} />
                    {extra} {/* Render extra content here */}
                </div>
            </div>
            {enabled && children}
        </div>
    );
};
