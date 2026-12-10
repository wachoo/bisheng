import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { writeSpaceAttribution } from "@/controllers/API/spaceAttribution";
import DepartmentSpaces from "@/pages/KnowledgePage/DepartmentSpaces";
import { SpaceAttribution } from "./SpaceAttribution";

vi.mock("react-i18next", () => ({ useTranslation: () => ({t: (key: string) => key}) }));
vi.mock("@/contexts/userContext", async () => {
  const {createContext} = await import("react");
  return {userContext: createContext({user:{user_id:1, tenant_id:1, is_child_admin:true}})};
});
vi.mock("@/pages/BuildPage/bench/DepartmentKnowledgeSpaceManagerDialog", () => ({DepartmentKnowledgeSpaceManagerDialog: () => null}));
vi.mock("@/controllers/API/departmentKnowledgeSpace", () => ({
  getSpaceStatus: async (departmentOnly: boolean) => [
    {id:1, name:"Team library", department_id:10, department_name:"Procurement", state:1, auth_type:"approval"},
    ...departmentOnly ? [] : [{id:2, name:"Private space", state:1, auth_type:"private"}],
  ],
}));
vi.mock("@/controllers/API/spaceAttribution", () => ({
  readSpaceAttribution: async () => ({
    departments: [{id:10,name:"Procurement"}, {id:11,name:"Planning"}],
    spaces: [{id:1,name:"Team library",department_id:10}],
    default_topic:"one",topics:[{id:"one",name:"Topic 1"}],
    default_knowledge_category_id:"other",categories:[{id:"other",name:"Other"}],rules:{},
  }),
  writeSpaceAttribution: vi.fn().mockResolvedValue({changed:2}),
}));
vi.mock("@/controllers/request", () => ({showApiError:vi.fn()}));

it("lets a tenant administrator see space status without file or global management actions", async () => {
  render(<QueryClientProvider client={new QueryClient()}><DepartmentSpaces /></QueryClientProvider>);
  expect(await screen.findByText("Team library")).toBeTruthy();
  expect(screen.queryByRole("button", {name:"spaces.manage"})).toBeNull();
  fireEvent.change(screen.getByRole("combobox"), {target:{value:"all"}});
  expect(await screen.findByText("Private space")).toBeTruthy();
  expect(screen.queryByRole("link")).toBeNull();
});

it("saves two department rules together and clears selections when changing to spaces", async () => {
  render(<QueryClientProvider client={new QueryClient()}><SpaceAttribution /></QueryClientProvider>);
  fireEvent.click(await screen.findByRole("checkbox", {name:"Procurement"}));
  fireEvent.click(screen.getByRole("checkbox", {name:"Planning"}));
  fireEvent.click(screen.getByRole("button", {name:"spaces.apply"}));
  await waitFor(() => expect(writeSpaceAttribution).toHaveBeenCalledWith({
    scope:"department",ids:[10,11],clear:false,topic:null,knowledge_category_id:null,
  }));
  fireEvent.change(screen.getByLabelText("spaces.by"), {target:{value:"space"}});
  expect(await screen.findByRole("checkbox", {name:"Team library"})).toBeTruthy();
  expect((screen.getByRole("button",{name:"spaces.apply"}) as HTMLButtonElement).disabled).toBe(true);
});
