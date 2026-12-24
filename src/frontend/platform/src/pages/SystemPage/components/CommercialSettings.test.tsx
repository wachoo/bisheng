import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useContext } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { locationContext } from "@/contexts/locationContext";
import { CommercialSettings } from "./CommercialSettings";

const api = vi.hoisted(() => ({ get: vi.fn(), save: vi.fn(), error: vi.fn(), apply: vi.fn() }));
vi.mock("@/controllers/API/commercialFeatures", () => ({
  getCommercialFeatures: api.get, saveCommercialFeature: api.save,
}));
vi.mock("@/controllers/request", () => ({ showApiError: api.error }));
vi.mock("@/controllers/API", () => ({}));
vi.mock("react-i18next", () => ({useTranslation: () => ({t: (key: string) => key})}));

function Fixture() {
  const context = useContext(locationContext);
  return <locationContext.Provider value={{...context, applyCommercialStatus: api.apply}}>
    <CommercialSettings />
  </locationContext.Provider>;
}
const state = { revision: 2, gateway_supported: true, supported: {controls: true, dashboard: false}, enabled: {controls: true, dashboard: false} };
afterEach(() => { cleanup(); vi.resetAllMocks(); });

it("locks unsupported settings and applies only committed changes", async () => {
  const updated = {...state, revision: 3, enabled: {controls: false, dashboard: false}};
  api.get.mockResolvedValueOnce(state).mockResolvedValue(updated);
  api.save.mockResolvedValue(updated);
  render(<Fixture />);
  const control = await screen.findByRole("switch", {name:"commercial.controls"});
  expect(screen.getByRole("switch", {name:"commercial.dashboard"})).toBeDisabled();
  expect(screen.getByText("commercial.controlsHint")).toBeTruthy();
  fireEvent.click(control);
  expect(api.save).toHaveBeenCalledWith(2, "controls", false);
  await waitFor(() => expect(api.apply).toHaveBeenCalledWith({commercial_controls:false, workbench_controls:false, dashboard_pro:false}));
  expect(control.getAttribute("aria-checked")).toBe("false");
});

it("refreshes a stale revision without automatically resubmitting", async () => {
  api.get.mockResolvedValue(state);
  api.save.mockRejectedValue(new Error("conflict"));
  render(<Fixture />);
  fireEvent.click(await screen.findByRole("switch", {name:"commercial.controls"}));
  await waitFor(() => expect(api.get).toHaveBeenCalledTimes(2));
  expect(api.save).toHaveBeenCalledTimes(1);
  expect(api.error).toHaveBeenCalledOnce();
  expect(api.apply).not.toHaveBeenCalled();
});

it("opens only workbench settings on a local deployment", async () => {
  const opened = {...state, gateway_supported: false};
  api.get.mockResolvedValueOnce({...opened, revision: 1, enabled: {controls: false, dashboard: false}})
    .mockResolvedValue(opened);
  api.save.mockResolvedValue(opened);
  render(<Fixture />);
  const control = await screen.findByRole("switch", {name: "commercial.controls"});
  expect(control).toBeEnabled();
  expect(control).toHaveAttribute("aria-checked", "false");
  expect(screen.getByText("commercial.localControlsHint")).toBeTruthy();
  fireEvent.click(control);
  await waitFor(() => expect(api.apply).toHaveBeenCalledWith({
    commercial_controls: false, workbench_controls: true, dashboard_pro: false,
  }));
  expect(control).toHaveAttribute("aria-checked", "true");
  expect(api.save).toHaveBeenCalledWith(1, "controls", true);
});
