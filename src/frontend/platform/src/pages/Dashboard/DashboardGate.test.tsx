import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen } from "@testing-library/react";
import { useContext } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { locationContext } from "@/contexts/locationContext";
import { DashboardGate } from "./DashboardGate";

const store = vi.hoisted(() => ({ reset: vi.fn(), setCurrentDashboardId: vi.fn() }));
vi.mock("@/store/dashboardStore", () => ({ useEditorDashboardStore: { getState: () => store } }));
vi.mock("./hook", () => ({DashboardQueryKey: "detail", DashboardsQueryKey: "list"}));
vi.mock("@/controllers/API", () => ({}));
vi.mock("react-i18next", () => ({useTranslation: () => ({t: (key: string) => key})}));
afterEach(cleanup);

it("unmounts advanced content and clears old data before returning to basic mode", () => {
  const client = new QueryClient();
  function Fixture({ enabled }: { enabled: boolean }) {
    const ctx = useContext(locationContext);
    return <QueryClientProvider client={client}>
      <locationContext.Provider value={{...ctx, appConfig: {isDashboardPro: enabled}}}>
        <DashboardGate advanced><div data-testid="advanced" /></DashboardGate>
      </locationContext.Provider>
    </QueryClientProvider>;
  }
  const view = render(<Fixture enabled />);
  expect(screen.getByTestId("advanced")).toBeTruthy();
  client.setQueryData(["detail", 42], {id:42});
  client.setQueryData(["list"], [42]);
  view.rerender(<Fixture enabled={false} />);
  expect(screen.queryByTestId("advanced")).toBeNull();
  expect(screen.getByRole("status").textContent).toBe("commercial.closed");
  expect(client.getQueryData(["detail", 42])).toBeUndefined();
  expect(client.getQueryData(["list"])).toBeUndefined();
  expect(store.setCurrentDashboardId).toHaveBeenLastCalledWith("");
});
