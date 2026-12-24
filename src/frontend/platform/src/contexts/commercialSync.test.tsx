import { act, cleanup, render, screen } from "@testing-library/react";
import { useContext } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { LocationProvider, locationContext } from "./locationContext";

const sync = vi.hoisted(() => vi.fn());
vi.mock("@/controllers/API/commercialFeatures", () => ({ getCommercialStatus: sync }));
vi.mock("@/controllers/API", () => ({
  getAppConfig: async () => ({pro:true, dashboard_pro:true}),
  getWorkstationConfigApi: async () => ({}),
}));
function Status() {
  const { appConfig: c, applyCommercialStatus } = useContext(locationContext);
  return <button onClick={() => applyCommercialStatus({commercial_controls:false,dashboard_pro:false})}>
    {[c.isPro, c.commercialControls, c.workbenchControls, c.isDashboardPro].join("/")}
  </button>;
}
afterEach(() => {cleanup(); vi.useRealTimers(); window.history.replaceState({}, "", "/");});

it("retains deployment identity and ignores a poll overtaken by a save", async () => {
  vi.useFakeTimers();
  window.history.replaceState({}, "", "/sys");
  let finish!: () => void;
  sync.mockImplementationOnce(() => new Promise(resolve => {
    finish = () => resolve({commercial_controls:true, dashboard_pro:true});
  })).mockResolvedValue({commercial_controls:false,dashboard_pro:true});
  await act(async () => {render(<LocationProvider><Status /></LocationProvider>);});
  await act(async () => {await vi.advanceTimersByTimeAsync(3000);});
  act(() => screen.getByText("true/true/true/true").click());
  await act(async () => finish());
  expect(screen.getByText("true/false/false/false")).toBeTruthy();
  await act(async () => {window.dispatchEvent(new Event("online"));});
  expect(screen.getByText("true/false/false/true")).toBeTruthy();
});

it("syncs a workbench-only change even when the other flags stay off", async () => {
  vi.useFakeTimers();
  window.history.replaceState({}, "", "/build/client");
  sync.mockResolvedValueOnce({commercial_controls:false, workbench_controls:false, dashboard_pro:false})
    .mockResolvedValue({commercial_controls:false, workbench_controls:true, dashboard_pro:false});
  await act(async () => {render(<LocationProvider><Status /></LocationProvider>);});
  await act(async () => {await vi.advanceTimersByTimeAsync(3000);});
  expect(screen.getByText("true/false/false/false")).toBeTruthy();
  await act(async () => {await vi.advanceTimersByTimeAsync(3000);});
  expect(screen.getByText("true/false/true/false")).toBeTruthy();
});
