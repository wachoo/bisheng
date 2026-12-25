import {
  isPlatformReleaseNoticeSeen,
  markPlatformReleaseNoticeSeen,
  platformReleaseNoticeKey,
} from "./platformReleaseNotice";

const notice = {
  revision: 2,
  version: "3.1.0",
  content: "更新内容",
  published_at: "2026-12-24T08:00:00+00:00",
};

beforeEach(() => localStorage.clear());

it("uses a revision-specific key and remembers dismissal", () => {
  const key = platformReleaseNoticeKey(notice);
  expect(key).toContain("3.1.0");
  expect(key).toContain("2");
  expect(isPlatformReleaseNoticeSeen(key)).toBe(false);
  markPlatformReleaseNoticeSeen(key);
  expect(isPlatformReleaseNoticeSeen(key)).toBe(true);
  expect(platformReleaseNoticeKey({ ...notice, revision: 3 })).not.toBe(key);
  expect(platformReleaseNoticeKey(notice, "user-1")).not.toBe(platformReleaseNoticeKey(notice, "user-2"));
  expect(platformReleaseNoticeKey(notice, "user-1")).toContain("user-1");
});

it("ignores missing keys and storage failures", () => {
  expect(isPlatformReleaseNoticeSeen("")).toBe(false);
  markPlatformReleaseNoticeSeen("");
  const getItem = jest.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
    throw new Error("blocked");
  });
  const setItem = jest.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
    throw new Error("blocked");
  });
  expect(isPlatformReleaseNoticeSeen("k")).toBe(false);
  expect(() => markPlatformReleaseNoticeSeen("k")).not.toThrow();
  getItem.mockRestore();
  setItem.mockRestore();
});
