import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, expect, it, vi } from "vitest";
import { DailyChatConfig } from "./DailyChatConfig";

const fixture = vi.hoisted(() => ({
  appConfig: { isPro: false, commercialControls: false, workbenchControls: true },
  user: { user_id: 1, is_child_admin: true },
  read: vi.fn(), write: vi.fn(), persist: vi.fn(),
}));
vi.mock("@/contexts/locationContext", async () => ({locationContext: (await import("react")).createContext(fixture)}));
vi.mock("@/contexts/userContext", async () => ({userContext: (await import("react")).createContext(fixture)}));
vi.mock("react-i18next", () => ({useTranslation: () => ({t: (key: string) => key})}));
vi.mock("@/controllers/request", () => ({handleUiRequest: (handler: unknown) => handler, showApiError: vi.fn()}));
vi.mock("@/controllers/API/sensitiveWordPolicy", () => ({
  getSensitiveWordPolicyApi: fixture.read, updateSensitiveWordPolicyApi: fixture.write, WORKBENCH_CHAT_POLICY: "workbench_chat",
}));
vi.mock("./index", () => ({
  useChatConfig: (_refs: unknown, _scope: number, before: () => Promise<boolean>) => ({
    formData: {models: [], sidebarIcon: {}, assistantIcon: {}, linsightConfig: {}, knowledgeBase: {}, fileUpload: {}},
    errors: {},
    handleSave: async () => { if (await before()) fixture.persist(); },
  }),
}));
vi.mock("./FormInput", () => ({FormInput: () => null}));
vi.mock("./IconUploadSection", () => ({IconUploadSection: () => null}));
vi.mock("./ToggleSection", () => ({ToggleSection: () => null}));
vi.mock("./ToolsConfig", () => ({default: () => null}));
vi.mock("./RecommendedAppsConfig", () => ({default: () => null}));
vi.mock("./OrgKbConfig", () => ({default: () => null}));
vi.mock("./Preview", () => ({default: () => null}));

afterEach(cleanup);
it("loads and saves a local policy only while the administrator can manage it", async () => {
  fixture.read.mockResolvedValue({enabled: false, custom_words: "keep", words_types: ["custom"]});
  fixture.write.mockResolvedValue({});
  const page = () => <MemoryRouter><DailyChatConfig /></MemoryRouter>;
  const {rerender} = render(page());
  await waitFor(() => expect(fixture.read).toHaveBeenCalledWith("workbench_chat"));
  fireEvent.click(screen.getByText("save"));
  await waitFor(() => expect(fixture.write).toHaveBeenCalledWith(expect.objectContaining({custom_words:"keep"}), "workbench_chat"));
  fixture.appConfig.workbenchControls = false;
  rerender(page());
  fireEvent.click(screen.getByText("save"));
  await waitFor(() => expect(fixture.persist).toHaveBeenCalledTimes(2));
  expect(fixture.write).toHaveBeenCalledTimes(1);
  fixture.user.is_child_admin = false;
  fixture.appConfig.workbenchControls = true;
  rerender(page());
  expect(fixture.read).toHaveBeenCalledTimes(1);
});
