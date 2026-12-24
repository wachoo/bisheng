import { fireEvent, render, screen } from "@testing-library/react";
import { ReleaseNoticeNotificationRow } from "./ReleaseNoticeNotificationRow";

jest.mock("~/hooks/useLocalize", () => ({
  __esModule: true,
  default: () => (key: string) => key,
}));

const notice = {
  revision: 2,
  version: "3.1.3",
  title: "",
  content: "Version update details",
  published_at: "2026-12-24T08:00:00Z",
};

it("renders a release note notification and opens it on click", () => {
  const onOpen = jest.fn();
  render(
    <ReleaseNoticeNotificationRow
      notice={notice}
      formatTime={() => "08:00"}
      unread
      onOpen={onOpen}
    />,
  );

  expect(screen.getByText("com_platform_release_notice.title")).toBeVisible();
  expect(screen.getByText("v3.1.3")).toBeVisible();
  expect(screen.getByText("Version update details")).toBeVisible();
  expect(screen.getByText("08:00")).toBeVisible();
  fireEvent.click(screen.getByRole("button"));
  expect(onOpen).toHaveBeenCalledTimes(1);
});
