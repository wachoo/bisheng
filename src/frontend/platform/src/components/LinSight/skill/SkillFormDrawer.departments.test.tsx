import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import type { SkillDetail } from "@/controllers/API/linsight";
import { SkillFormDrawer } from "./SkillFormDrawer";

const api = vi.hoisted(() => ({
    superAdmin: true,
    getDepartment: vi.fn(),
    saveDepartment: vi.fn(),
    updateSkill: vi.fn(),
    readTopic: vi.fn(),
}));

vi.mock("@/contexts/userContext", async () => {
    const { createContext } = await import("react");
    return {
        userContext: createContext({ user: { user_id: 1, tenant_id: 1, get is_global_super() { return api.superAdmin; } } }),
    };
});
vi.mock("@/controllers/API/companyBoards", () => ({
    getAssetDepartment: api.getDepartment,
    saveAssetDepartment: api.saveDepartment,
}));
vi.mock("@/controllers/API/linsight", () => ({ skillApi: { updateSkillForm: api.updateSkill } }));
vi.mock("@/controllers/request", () => ({ default: { get: api.readTopic }, showApiError: vi.fn() }));

const skill: SkillDetail = {
    id: 7, name: "reports", display_name: "Reports", description: "Report skill", enabled: true,
    default_checked: false, source: "manual", preview: "# Report", source_text: "", files: [],
};

function renderSkillEditor() {
    api.readTopic.mockResolvedValue({ topics: [], categories: [], topic: null, revision: 0 });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return render(
        <QueryClientProvider client={client}>
            <SkillFormDrawer open editing={skill} onOpenChange={vi.fn()} onSaved={vi.fn()} />
        </QueryClientProvider>,
    );
}

it("saves the assignment from the Skill editor without resaving skill content", async () => {
    api.superAdmin = true;
    api.getDepartment.mockResolvedValue({
        item: { id: "skill:7", department_id: null, override_department_id: null, revision: 4 },
        departments: [{ id: 21, name: "Operations", parent_id: null }],
    });
    api.saveDepartment.mockResolvedValue({ revision: 5, override_department_id: 21 });
    renderSkillEditor();

    fireEvent.click(await screen.findByRole("button", { name: "assetDepartments.editAsset" }));
    fireEvent.click(await screen.findByRole("button", { name: "Operations" }));
    fireEvent.click(screen.getByRole("button", { name: "assetDepartments.save" }));

    await waitFor(() => expect(api.saveDepartment).toHaveBeenCalledWith("skill:7", 21, 4, null));
    expect(api.updateSkill).not.toHaveBeenCalled();
});

it("hides the department field from other Skill editors", async () => {
    api.superAdmin = false;
    api.getDepartment.mockClear();
    renderSkillEditor();

    expect(await screen.findByDisplayValue("Reports")).toBeInTheDocument();
    expect(screen.queryByText("assetDepartments.field")).not.toBeInTheDocument();
    expect(api.getDepartment).not.toHaveBeenCalled();
});
