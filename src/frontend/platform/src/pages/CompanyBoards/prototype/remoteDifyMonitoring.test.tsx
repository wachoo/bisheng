import { act, fireEvent, render, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import type { HealthAsset, EntryHealth, OperationalAsset } from "@/controllers/API/companyMonitoring";
import { AssetHealth } from "@/components/AssetHealth";
import { requestHealth } from "@/controllers/API/assetHealth";
import { OutageSummary } from "./MonitorDetail";
import { managementRequestScope } from "@/controllers/managementScope";
import { getBoardHealth, getHealthHistory, getMonitoring } from "@/controllers/API/companyMonitoring";
import { HealthHistory, HealthLabel, HealthProvider, joinLedger, scopedAssets, useBoardHealth } from "../BoardHealth";
import type { PrototypeDetailProps } from "./types";
import { HealthRing, ManagementCards, MonitorDetail } from "./Monitor";
import { MonitorTrend } from "./MonitorTrend";
import { health } from "./MonitorParts";

vi.mock("@/controllers/API/assetHealth", () => ({ requestHealth: vi.fn() }));
vi.mock("@/controllers/request", () => ({ default: {} }));
vi.mock("@/controllers/API/companyMonitoring", () => ({ getBoardHealth: vi.fn(), getHealthHistory: vi.fn(), getMonitoring: vi.fn() }));
vi.mock("@/controllers/managementScope", () => ({ managementRequestScope: vi.fn(() => 1) }));
vi.mock("@/contexts/userContext", async () => ({
  userContext: (await import("react")).createContext({ user: { user_id: 1, tenant_id: 1 } }),
}));

const nativeAsset: OperationalAsset = {
  id: "assistant:observed", kind: "employee", name: "Native", department_id: null,
  scene_ids: [], monitored: true, success: 2, failed: 0, last: null,
};
const remoteAsset: OperationalAsset = {
  ...nativeAsset,
  id: "app:remote", name: "Dify", monitored: false, success: 0, execution_observation: "external",
};
const asOf = "2026-12-22T10:00:00Z";
function current(asset: Omit<HealthAsset, "entry_health" | "topic_ids">, status: EntryHealth["status"]): HealthAsset {
  return { ...asset, topic_ids: ["alpha"], entry_health: {
    status, reason: "ok", checked_at: asOf, last_reachable_at: null, latency_ms: null,
    abnormal_since: null, http_status: null, evidence_type: "site",
  } };
}
const online = current(remoteAsset, "normal");
const outage = current(nativeAsset, "abnormal");
const skill = current({ id: "skill:1", name: "Toolbox", kind: "skill", department_id: 5, scene_ids: ["s"] }, "checking");
const kb = current({ id: "knowledge:2", name: "Docs", kind: "knowledge", department_id: null, scene_ids: [] }, "unknown");

function view(rows: HealthAsset[]) {
  const execution = [nativeAsset, remoteAsset];
  const assets = joinLedger(rows, execution, []);
  const open = vi.fn();
  const result = render(<>
    <ManagementCards assets={assets} execution={execution} open={open} />
    <HealthRing assets={assets} asOf={asOf} open={open} />
  </>);
  return { ...result, open };
}

describe("current asset health", () => {
  it("includes remote and Skill assets in health without changing execution statistics", () => {
    const { container, open } = view([online, outage, skill, kb]);
    expect(container.querySelectorAll(".om-metric > strong")[0]).toHaveTextContent("4");
    expect(container.querySelectorAll(".om-metric > strong")[1]).toHaveTextContent("100.0%");
    expect(container.querySelector(".om-ring strong")).toHaveTextContent("75.0%");
    expect(container.querySelector(".om-ring small")).toHaveTextContent("25.0%");
    for (const status of ["checking", "normal", "abnormal", "unknown"]) {
      const button = container.querySelector(".om-legend [data-op-drill=" + status + "]")!;
      expect(button.querySelector("strong")).toHaveTextContent("1");
      fireEvent.click(button);
      expect(open).toHaveBeenLastCalledWith("monitor:ledger:" + status, expect.any(String));
    }
  });

  it("reconciles the design sample across all four kinds and the Skill filter", () => {
    const rows = [online, kb, skill, current({ ...nativeAsset, kind: "tool", id: "tool:1" }, "normal")];
    const sample = [[60, 2, 2, 4], [34, 0, 1, 3], [88, 1, 2, 5], [35, 1, 3, 3]]
      .flatMap((counts, kind) => counts.flatMap((count, status) => Array.from({ length: count }, (_, index) =>
        current({ ...rows[kind], id: [kind, status, index].join(":") }, (["normal", "checking", "abnormal", "unknown"] as const)[status]))));
    const all = view(sample);
    expect(all.container.querySelector(".om-ring strong")).toHaveTextContent("93.9%");
    expect(all.container.querySelector(".om-ring small")).toHaveTextContent("88.9%");
    expect(all.container.querySelector(".om-legend [data-op-drill=abnormal] strong")).toHaveTextContent("8");
    expect(all.container.querySelector(".om-legend [data-op-drill=unknown] strong")).toHaveTextContent("15");
    const filtered = view(sample.filter(row => row.kind === "skill"));
    expect(filtered.container.querySelector(".om-ring strong")).toHaveTextContent("94.8%");
  });

  it("counts remote-only health and distinguishes empty from unknown", () => {
    for (const [rows, expected] of [[[online], "100.0%"], [[kb], "0.0%"], [[], "—"]] as [HealthAsset[], string][]) {
      const { container, unmount } = view(rows);
      expect(container.querySelector(".om-ring strong")).toHaveTextContent(expected);
      expect(container.querySelector(".om-ring small")).toHaveTextContent(expected);
      unmount();
    }
  });

  it("never infers health from execution success and scopes current data independently", () => {
    expect(health(nativeAsset)).toBe("unknown");
    expect(joinLedger([outage], [], [])[0]).toMatchObject({ monitored: false, success: 0 });
    const assets = new Map([skill, online, outage, kb].map(a => [a.id, a]));
    const scoped = scopedAssets(assets, { topic: "alpha", scene: "s", department: "5", kind: "skill" });
    expect(scoped).toEqual([skill]);
    const ledger = joinLedger(scoped, [], [{ asset_id: skill.id, count: 12 }]);
    expect(ledger[0]).toMatchObject({ uses: 12, success: 0, monitored: false });
    expect(health(ledger[0])).toBe("checking");
  });

  it("links unobserved external executions separately from unknown health", () => {
    const open = vi.fn();
    const { container } = render(<MonitorTrend snapshot={{ assets: [remoteAsset], filters: { topics: [], scenes: [] }, days: [] }}
      period="2026-12" cutoff="2026-12-22" open={open} />);
    fireEvent.click(container.querySelector(".al-link")!);
    expect(open).toHaveBeenCalledWith("monitor:ledger:unobserved", expect.any(String));
  });

  it("loads status changes only when expanded and uses the requested asset and board", async () => {
    vi.mocked(getHealthHistory).mockResolvedValue({ items: [
      { status: "normal", previous: "inactive", reason: "online", occurred_at: asOf },
    ] });
    const { container } = render(<QueryClientProvider client={new QueryClient()}>
      <HealthHistory board="lead" id={online.id} />
    </QueryClientProvider>);
    expect(getHealthHistory).not.toHaveBeenCalled();
    fireEvent.click(container.querySelector("summary")!);
    await waitFor(() => expect(container.querySelector("time")).toHaveAttribute("datetime", asOf));
    expect(getHealthHistory).toHaveBeenCalledWith("lead", online.id);
    expect(container.querySelector("li")).toHaveTextContent("→");
  });

  it("uses current status and filters in a historical ledger, even for assets missing from that month", async () => {
    vi.mocked(getBoardHealth).mockResolvedValue({
      assets: [online, outage, skill], pending_count: 0, as_of: asOf,
      filters: { topics: [{ id: "alpha", name: "Alpha" }], scenes: [{ id: "s", topic_id: "alpha", name: "Scene" }] },
    });
    vi.mocked(getMonitoring).mockResolvedValue({
      assets: [nativeAsset], filters: { topics: [], scenes: [] }, days: [],
    });
    const props = {
      board: "monitor", period: "2025-10", target: "monitor:ledger:abnormal",
      data: { departments: [], cutoff: "2025-10-31", runtime: { usage: [] } },
    } as unknown as PrototypeDetailProps;
    const { container } = render(<MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <QueryClientProvider client={new QueryClient()}>
        <HealthProvider board="monitor"><MonitorDetail {...props} /></HealthProvider>
      </QueryClientProvider>
    </MemoryRouter>);
    await waitFor(() => expect(container.querySelector(".al-table-wrap")).toHaveTextContent("Native"));
    expect(container.querySelector(".al-table-wrap")).not.toHaveTextContent("Dify");
    expect(container.querySelector("[data-op-field=scene]")).toHaveTextContent("Scene");
    fireEvent.click(container.querySelector("[data-op-health=normal]")!);
    await waitFor(() => expect(container.querySelector(".al-table-wrap")).toHaveTextContent("Dify"));
    fireEvent.click(container.querySelector("[data-op-health=checking]")!);
    await waitFor(() => expect(container.querySelector(".al-table-wrap")).toHaveTextContent("Toolbox"));
    expect(getBoardHealth).toHaveBeenCalledTimes(1);
  });

  it("drops the previous tenant's healthy status when management scope changes", async () => {
    vi.mocked(getBoardHealth)
      .mockResolvedValueOnce({ assets: [online], pending_count: 0, as_of: asOf })
      .mockResolvedValueOnce({ assets: [{ ...online, entry_health: outage.entry_health }], pending_count: 0, as_of: asOf });
    const result = render(<QueryClientProvider client={new QueryClient()}>
      <HealthProvider board="monitor"><HealthLabel id={online.id} /></HealthProvider>
    </QueryClientProvider>);
    await waitFor(() => expect(result.container.querySelector(".wr-ok")).toBeTruthy());
    vi.mocked(managementRequestScope).mockReturnValue(2);
    act(() => { window.dispatchEvent(new Event("bisheng:management-scope-changed")); });
    expect(result.container.querySelector(".wr-ok")).toBeNull();
    await waitFor(() => expect(result.container.querySelector(".wr-error")).toBeTruthy());
    result.unmount();
    vi.mocked(managementRequestScope).mockReturnValue(1);
  });

  it("shares one health request between views and leaves historical assets out of scope", async () => {
    vi.mocked(getBoardHealth).mockClear();
    vi.mocked(getBoardHealth).mockResolvedValue({ assets: [online], pending_count: 0, as_of: asOf });
    const client = new QueryClient();
    const { container } = render(<QueryClientProvider client={client}>
      <HealthProvider board="monitor"><HealthLabel id={online.id} /><HealthLabel id="retired" /></HealthProvider>
    </QueryClientProvider>);
    await waitFor(() => expect(container.querySelectorAll(".wr-ok")).toHaveLength(1));
    expect(container.querySelectorAll(".wr-idle")).toHaveLength(1);
    expect(getBoardHealth).toHaveBeenCalledTimes(1);
    expect(getBoardHealth).toHaveBeenCalledWith("monitor");
  });
  it("groups only scoped, currently abnormal assets and removes recovered members", () => {
    const tools = Array.from({ length: 12 }, (_, i): HealthAsset => ({
      ...outage, id: "tool:" + i, name: "MCP " + i, kind: "tool", department_id: 1,
      entry_health: { ...outage.entry_health, reason: "timeout", outage_group: "opaque-a" },
    }));
    const other = {
      ...tools[0], id: "tool:12", name: "Other", department_id: 2,
      entry_health: { ...tools[0].entry_health, outage_group: "opaque-b" },
    };
    const scope = (rows: HealthAsset[], department = "") => joinLedger(
      scopedAssets(new Map(rows.map(row => [row.id, row])), { topic: "", scene: "", kind: "", department }), [], [],
    );
    const open = vi.fn();
    const view = (rows: HealthAsset[], dept = "") => <OutageSummary assets={scope(rows, dept)} open={open} />;
    const { container, rerender } = render(view([...tools, other]));
    expect(container.querySelectorAll("details")).toHaveLength(2);
    expect(container.querySelectorAll("details:first-of-type li")).toHaveLength(12);
    expect(container.innerHTML).not.toContain("opaque");
    rerender(view([...tools, other], "1"));
    expect(container.querySelectorAll("details")).toHaveLength(1);
    expect(container).not.toHaveTextContent("Other");
    fireEvent.click(container.querySelector("summary")!);
    fireEvent.click(container.querySelector("li button")!);
    expect(open).toHaveBeenCalledWith("asset:tool:0?window=month", "MCP 0");
    const recovered = tools.map(row => ({ ...row, entry_health: { ...row.entry_health, status: "normal" as const } }));
    rerender(view([recovered[0], ...tools.slice(1)]));
    expect(container.querySelectorAll("li")).toHaveLength(11);
    rerender(view(recovered));
    expect(container.querySelector("details")).toBeNull();
  });

  it.each([
    [302, "redirect"], [401, "auth"], [403, "auth"], [404, "notFound"],
    [405, "method"], [501, "method"], [503, "server"],
  ] as const)("explains HTTP %i on both management and board labels without changing health", async (code, note) => {
    const entry = { ...online.entry_health, http_status: code, reason: "http_response" };
    vi.mocked(requestHealth).mockImplementationOnce((_scope, _key, receive) => receive(entry));
    vi.mocked(getBoardHealth).mockResolvedValueOnce({ assets: [{ ...online, entry_health: entry }], pending_count: 0, as_of: asOf });
    const { container } = render(<QueryClientProvider client={new QueryClient()}>
      <HealthProvider board="monitor"><HealthLabel id={online.id} details /></HealthProvider>
      <AssetHealth assetKey={online.id} />
    </QueryClientProvider>);
    const hint = "HTTP " + code + " · http." + note;
    await waitFor(() => expect(container.querySelector(".wr-ok")).toHaveTextContent(hint));
    expect(container.querySelector(".text-success")?.getAttribute("title")).toContain(hint);
  });
  it("retains only the last authorized list and its timestamp on a catalog outage", async () => {
    vi.mocked(getBoardHealth)
      .mockResolvedValueOnce({ assets: [online, outage], pending_count: 0, as_of: asOf })
      .mockResolvedValueOnce({ unavailable: true })
      .mockResolvedValueOnce({ unavailable: true })
      .mockResolvedValueOnce({ assets: [online], pending_count: 0, as_of: asOf });
    const client = new QueryClient();
    function Inventory() {
      const pulse = useBoardHealth();
      return <>{[...pulse.assets.values()].map(row => <div key={row.id}>
        {row.name}<HealthLabel id={row.id} details />
      </div>)}</>;
    }
    const { container } = render(<QueryClientProvider client={client}>
      <HealthProvider board="monitor"><Inventory /></HealthProvider>
    </QueryClientProvider>);
    await waitFor(() => expect(container.querySelector(".wr-ok")).toBeTruthy());
    await act(async () => { await client.refetchQueries(); });
    await waitFor(() => expect(container.querySelector("[role=alert] time")).toHaveAttribute("datetime", asOf));
    expect(container.querySelectorAll(".wr-idle")).toHaveLength(2);
    expect(container).toHaveTextContent("Dify");
    expect(container).toHaveTextContent("Native");
    expect(container.querySelector(".wr-ok, .wr-error")).toBeNull();
    fireEvent.click(container.querySelector("[role=alert] button")!);
    await waitFor(() => expect(client.isFetching()).toBe(0));
    expect(container.querySelectorAll(".wr-idle")).toHaveLength(2);
    fireEvent.click(container.querySelector("[role=alert] button")!);
    await waitFor(() => expect(container.querySelector(".wr-ok")).toBeTruthy());
    expect(container.querySelector("[role=alert]")).toBeNull();
    expect(container).not.toHaveTextContent("Native");
  });

  it("does not restore a previously authorized list after access is denied or the board changes", async () => {
    vi.mocked(getBoardHealth)
      .mockResolvedValueOnce({ assets: [online], pending_count: 0, as_of: asOf })
      .mockRejectedValueOnce(new Error("403"))
      .mockResolvedValueOnce({ unavailable: true })
      .mockResolvedValueOnce({ unavailable: true });
    const client = new QueryClient({ logger: { log: vi.fn(), warn: vi.fn(), error: vi.fn() } });
    const panel = (board: "lead" | "monitor") => <QueryClientProvider client={client}>
      <HealthProvider board={board}><HealthLabel id={online.id} /></HealthProvider>
    </QueryClientProvider>;
    const { container, rerender } = render(panel("monitor"));
    await waitFor(() => expect(container.querySelector(".wr-ok")).toBeTruthy());
    await act(async () => { await client.refetchQueries(); });
    await waitFor(() => expect(container.querySelector(".wr-ok")).toBeNull());
    await act(async () => { await client.refetchQueries(); });
    await waitFor(() => expect(container.querySelector("[role=alert]")).toBeTruthy());
    expect(container.querySelector("time")).toBeNull();
    rerender(panel("lead"));
    await waitFor(() => expect(container.querySelector("[role=alert]")).toBeTruthy());
    expect(container.querySelector("time")).toBeNull();
  });
});
