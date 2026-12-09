import { render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { MonitorSnapshot, OperationalAsset } from "@/controllers/API/companyMonitoring";
import { HealthRing, ManagementCards } from "./Monitor";

const nativeAsset: OperationalAsset = {
  id: "assistant:observed", kind: "employee", name: "Native", department_id: null,
  scene_ids: [], monitored: true, success: 2, failed: 0, last: null,
};
const remoteAsset: OperationalAsset = {
  ...nativeAsset,
  id: "app:remote", name: "Dify", monitored: false, success: 0, execution_observation: "external",
};

function view(assets: OperationalAsset[]) {
  const snapshot: MonitorSnapshot = { assets, days: [], filters: { scenes: [], topics: [] } };
  const open = vi.fn();
  return render(<><ManagementCards assets={assets} open={open} /><HealthRing snapshot={snapshot} open={open} /></>);
}

describe("remote Dify monitoring", () => {
  it("counts the employee in all assets and keeps the monitoring denominator at two", () => {
    const { container } = view([
      nativeAsset,
      { ...nativeAsset, id: "assistant:unobserved", monitored: false, success: 0 },
      remoteAsset,
    ]);
    expect(container.querySelectorAll(".om-metric > strong")[0]).toHaveTextContent("3项");
    expect(container.querySelector(".om-ring strong")).toHaveTextContent("50.0%");
    expect(container.querySelector('[data-op-drill="未监测"] strong')).toHaveTextContent("1");
  });

  it("keeps coverage unavailable when every managed asset is remote", () => {
    const { container } = view([remoteAsset]);
    expect(container.querySelectorAll(".om-metric > strong")[0]).toHaveTextContent("1项");
    expect(container.querySelector(".om-ring strong")).toHaveTextContent("—");
  });
});
