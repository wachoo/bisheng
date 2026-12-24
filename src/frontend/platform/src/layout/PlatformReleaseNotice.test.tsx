import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import type { ContextType } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { locationContext } from "@/contexts/locationContext";
import { userContext } from "@/contexts/userContext";
import { PlatformReleaseNotice, platformReleaseNoticeKey } from "./PlatformReleaseNotice";

vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: (key: string) => key }) }));

const notice = {
  revision: 2,
  version: "3.1.0",
  title: "Platform update",
  content: "New release note",
  published_at: "2026-12-24T08:00:00+00:00",
};

function showNotice(value = notice, userId = 1) {
  const location = {
    appConfig: { platformReleaseNotice: value },
    reloadConfig: vi.fn(),
  } as unknown as ContextType<typeof locationContext>;
  const auth = { user: { user_id: userId } } as unknown as ContextType<typeof userContext>;
  return render(
    <locationContext.Provider value={location}>
      <userContext.Provider value={auth}>
        <PlatformReleaseNotice />
      </userContext.Provider>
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
  expect(screen.getByText("Platform update")).toBeInTheDocument();
  expect(screen.getByText("v3.1.0")).toBeInTheDocument();
  expect(screen.getByText("New release note")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "releaseNote.gotIt" }));
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(localStorage.getItem(platformReleaseNoticeKey(notice, 1))).toBe("1");

  showNotice();
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("shows a new revision even after an earlier notice was dismissed", () => {
  localStorage.setItem(platformReleaseNoticeKey(notice, 1), "1");
  showNotice({ ...notice, revision: 3, content: "Fix note" });
  expect(screen.getByText("Fix note")).toBeInTheDocument();
});

it("keeps dismissal scoped to the signed-in user", () => {
  showNotice(notice, 1);
  fireEvent.click(screen.getByRole("button", { name: "releaseNote.gotIt" }));
  cleanup();
  showNotice(notice, 2);
  expect(screen.getByRole("dialog")).toBeInTheDocument();
});
