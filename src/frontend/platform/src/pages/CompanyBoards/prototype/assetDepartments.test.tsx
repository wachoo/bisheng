import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";
import { userContext } from "@/contexts/userContext";
import request from "@/controllers/request";
import { AssetDepartmentSetting } from "../AssetDepartment";
import { BoardLayerContext } from "../BoardLayerContext";
import { SubjectDetail } from "./SubjectDetail";
import type { PrototypeDetailProps } from "./types";

vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock("@/controllers/request", () => ({
  default: { get: vi.fn(), put: vi.fn() },
  showApiError: vi.fn(),
}));
vi.mock("@/contexts/userContext", async () => {
  const { createContext } = await import("react");
  return { userContext: createContext({ user: { user_id: 1, tenant_id: 1 } }) };
});
vi.mock("@/controllers/managementScope", () => ({
  managementRequestScope: () => 5,
}));

beforeEach(() => vi.resetAllMocks());

function showSkill(personal = false, active = false, open = vi.fn()) {
  const props: PrototypeDetailProps = {
    board: "lead", target: "asset:skill:27", title: "Usage Skill", period: "2026-12", range: "all",
    access: { lead: true, monitor: true, manage: true, resolve: true, assign_asset_department: true },
    registers: [], changePeriod: vi.fn(), open,
    data: {
      year: 2026, month: 12, cutoff: "2026-12-10", catalog_as_of: "2026-12-10",
      assets: [{
        id: "skill:27", kind: "skill", name: personal ? "Monthly report" : "Usage Skill",
        department_id: 10, department_name: "Operations / Dispatch",
        personal_skill: personal, description: personal ? null : "Description",
      }],
      departments: [{ id: 10, name: "Operations" }],
      ledger: [],
      runtime: {
        scope: "published", observed_runs: 0, successful_tasks: null, failed_tasks: null, active_seconds: null,
        timed_tasks: 0, timing_coverage: null, tool_success: null, tool_failure: null, skill_calls: null,
        knowledge_success: null, file_outputs: null, code_versions: null, deliverables: null, coverage_note: "",
        recent_runs: [], usage: [], department_usage: [], detail_access: false, observed_timing_coverage: null,
      },
      strategy: {
        employee_built: 0, scene_launched: 0, knowledge_verified: 0, employee_target: null, scene_target: null,
        knowledge_planned: 0, knowledge_categories: [],
      },
      satisfaction: { successful: 0, linked: 0, negative: 0, positive_rate: null },
    },
  };
  if (personal) props.registers.push({
    id: "profile", revision: 1, year: 2026, kind: "asset-profile",
    name: "Legacy profile", parent_id: "skill:27", date: "2026-12-01",
    fields: { description: "Private legacy description" },
  });
  render(<QueryClientProvider client={new QueryClient()}><BoardLayerContext.Provider value={{ active }}>
    <SubjectDetail {...props} />
  </BoardLayerContext.Provider></QueryClientProvider>);

  return within(screen.getByRole("heading", { name: personal ? "assetDepartments.personalSkill" : "assetDepartments.skillContent" }).closest("article")!);
}

function openSettings(isAdmin: boolean, submit = vi.fn()) {
  const user = { user_id: 1, tenant_id: 1, is_global_super: isAdmin };
  render(<userContext.Provider value={{ user } as React.ContextType<typeof userContext>}>
    <QueryClientProvider client={new QueryClient()}>
      <form onSubmit={submit}><AssetDepartmentSetting assetId="skill:27" assetName="Usage Skill" /></form>
    </QueryClientProvider>
  </userContext.Provider>);
}

const assignmentEndpoint = "/api/v1/company-boards/asset-departments";

it("shows a read-only department and Skill description even to a system administrator on the board", () => {
  const content = showSkill();
  expect(content.getByText("Operations / Dispatch")).toBeInTheDocument();
  expect(content.getByText("Description")).toBeInTheDocument();
  expect(content.getAllByRole("term").map(element => element.textContent))
    .toEqual(["assetDepartments.field", "assetDepartments.skillDescription"]);
  expect(content.queryByRole("button")).not.toBeInTheDocument();
  expect(content.queryByRole("combobox")).not.toBeInTheDocument();
  expect(request.get).not.toHaveBeenCalled();
});

it("keeps the legacy description out of the personal Skill detail", () => {
  const content = showSkill(true);
  expect(content.getByText("Operations / Dispatch")).toBeInTheDocument();
  expect(content.getByText("Monthly report")).toBeInTheDocument();
  expect(content.queryByText("assetDepartments.skillDescription")).not.toBeInTheDocument();
  expect(content.queryByText("Private legacy description")).not.toBeInTheDocument();
});

it("uses recorded personal Skill reads for KPIs, Beijing dates, trends and monthly drill-down", async () => {
  vi.mocked(request.get).mockImplementation(async (url: string) => url.endsWith("asset-activity") ? {
    known: true, last: "2026-12-08T16:10:00", series: [
      { date: "2026-12-01", success: 0, failed: 0, entered: 6 },
    ],
  } : {});
  const open = vi.fn();
  showSkill(true, true, open);
  const monthly = await screen.findByRole("button", { name: /2026-12.*dailyUsage/ });
  expect(screen.getByRole("img")).toHaveTextContent("6");
  const metrics = Array.from(document.querySelectorAll(".va-kpi b"), node => node.firstChild?.textContent);
  expect(metrics).toEqual(["6", "0.6", "2026-12-09"]);
  fireEvent.click(monthly);
  expect(open).toHaveBeenCalledWith("asset:skill:27", "Monthly report", { kind: "month", month: "2026-12" });
});

it("explains missing personal Skill usage without claiming zero runs", async () => {
  vi.mocked(request.get).mockResolvedValue({ known: false, series: [], last: null });
  showSkill(true, true);
  expect(await screen.findByText("assetDepartments.noSkillRecords")).toBeInTheDocument();
  expect(document.querySelector(".va-kpi b")?.firstChild?.textContent).toBe("—");
});

it("hides the department field and skips its API for ordinary settings editors", () => {
  openSettings(false);
  expect(screen.queryByText("assetDepartments.field")).not.toBeInTheDocument();
  expect(request.get).not.toHaveBeenCalled();
});

it("updates only the department in the management tenant from an existing edit form", async () => {
  const departments = [
    { id: 10, name: "Operations" },
    { id: 12, name: "Operations / Dispatch", parent_id: 10 },
    { id: 13, name: "Logistics", parent_id: 99 },
  ];
  let asset = {
    id: "skill:27", name: "Personal assistant Skill", kind: "skill",
    department_id: 10, override_department_id: null as number | null, revision: 3,
  };
  vi.mocked(request.get).mockImplementation(async () => ({ item: asset, departments }));
  vi.mocked(request.put).mockImplementation(async (_url, update) => {
    const { department_id, revision } = update as { department_id: number; revision: number };
    asset = { ...asset, department_id, override_department_id: department_id, revision: revision + 1 };
    return { revision: asset.revision, override_department_id: department_id };
  });
  const submit = vi.fn();
  openSettings(true, submit);
  fireEvent.click(await screen.findByRole("button", { name: "assetDepartments.editAsset" }));
  expect(await screen.findByRole("button", { name: "Logistics" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Dispatch" })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "bs:organization.expandDepartment" }));
  fireEvent.click(await screen.findByRole("button", { name: "Dispatch" }));
  expect(await screen.findByText("Operations / Dispatch")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "assetDepartments.save" }));
  await waitFor(() => expect(request.put).toHaveBeenCalledWith(
    assignmentEndpoint + "/skill%3A27", { department_id: 12, revision: 3 }, { headers: { "X-Management-Tenant": "5" } },
  ));
  expect(submit).not.toHaveBeenCalled();
});

it("saves automatic ownership when clearing a manual department", async () => {
  vi.mocked(request.get).mockResolvedValue({
    item: { id: "skill:27", name: "Usage Skill", department_id: 10, override_department_id: 10, revision: 3 },
    departments: [{ id: 10, name: "Operations" }],
  });
  vi.mocked(request.put).mockResolvedValue({ revision: 4, override_department_id: null });
  openSettings(true);
  fireEvent.click(await screen.findByRole("button", { name: "assetDepartments.editAsset" }));
  fireEvent.click(await screen.findByRole("button", { name: "assetDepartments.automatic" }));
  fireEvent.click(screen.getByRole("button", { name: "assetDepartments.save" }));
  await waitFor(() => expect(request.put).toHaveBeenCalledWith(
    assignmentEndpoint + "/skill%3A27", { department_id: null, revision: 3 }, { headers: { "X-Management-Tenant": "5" } },
  ));
});
