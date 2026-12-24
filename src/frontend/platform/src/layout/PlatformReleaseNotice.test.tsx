import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { locationContext } from "@/contexts/locationContext";
import { PlatformReleaseNotice, platformReleaseNoticeKey } from "./PlatformReleaseNotice";

vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

const notice = {
  revision: 2,
  version: "3.1.0",
  title: "平台更新",
  content: "新增版本日志通知",
  published_at: "2026-12-24T08:00:00+00:00",
};

function showNotice(value = notice) {
  return render(
    <locationContext.Provider value={{ appConfig: { platformReleaseNotice: value } } as any}>
      <PlatformReleaseNotice />
    </locationContext.Provider>,
  );
}

afterEach(() => {
  cleanup();
  localStorage.clear();
});

it("shows a published notice until it is dismissed and remembers that revision", () => {
  showNotice();
  expect(screen.getByRole("dialog")).toBeInTheDocument();
  expect(screen.getByText("平台更新")).toBeInTheDocument();
  expect(screen.getByText("v3.1.0")).toBeInTheDocument();
  expect(screen.getByText("新增版本日志通知")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "releaseNote.gotIt" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(localStorage.getItem(platformReleaseNoticeKey(notice))).toBe("1");

  showNotice();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("shows a new revision even after an earlier notice was dismissed", () => {
  localStorage.setItem(platformReleaseNoticeKey(notice), "1");
  showNotice({ ...notice, revision: 3, content: "修复内容" });
  expect(screen.getByText("修复内容")).toBeInTheDocument();
});
