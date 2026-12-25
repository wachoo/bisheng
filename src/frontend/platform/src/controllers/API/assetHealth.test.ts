import { afterEach, expect, it, vi } from "vitest";
import { requestHealth } from "./assetHealth";

const post = vi.hoisted(() => vi.fn());
vi.mock("@/controllers/request", () => ({ default: { post } }));

afterEach(() => {
  vi.useRealTimers();
  post.mockReset();
});

it("batches unique visible keys by scope and clears missing or failed results", async () => {
  vi.useFakeTimers();
  post.mockResolvedValueOnce({ "app:0": { status: "normal" } })
    .mockResolvedValueOnce({}).mockRejectedValueOnce(new Error("denied"));
  const normal = vi.fn();
  const hidden = vi.fn();
  const other = vi.fn();
  requestHealth("a", "app:0", normal);
  requestHealth("a", "app:0", normal);
  for (let i = 1; i <= 100; i++) requestHealth("a", "app:" + i, hidden);
  requestHealth("b", "app:0", other);
  await vi.advanceTimersByTimeAsync(30);
  expect(post.mock.calls.map(([, body]) => body.keys.length)).toEqual([100, 1, 1]);
  expect(normal).toHaveBeenCalledTimes(2);
  expect(normal).toHaveBeenCalledWith({ status: "normal" });
  expect(hidden).toHaveBeenCalledTimes(100);
  expect(hidden).toHaveBeenCalledWith(undefined);
  expect(other).toHaveBeenCalledWith(undefined);
});
