import { expect, it } from "vitest";
import { bubbleColor, bubblePositions } from "./employeeCloud";

it("packs a small cloud around the busiest employee without changing relative area", () => {
  const values = [8, 6, 5, 1, 1];
  const dots = bubblePositions(values, 716, 190);
  expect(dots).toEqual(bubblePositions(values, 716, 190));
  expect(Math.max(...dots.map(d => d.y)) - Math.min(...dots.map(d => d.y))).toBeGreaterThan(70);
  expect(dots[0].x).toBeCloseTo(358, -1);
  dots.forEach(({ r, y }, i) => {
    expect((r / dots[0].r) ** 2).toBeCloseTo(values[i] / values[0]);
    expect(y + r).toBeLessThanOrEqual(190);
  });
});

it.each([6, 10, 20, 30])("fits %i employees on a desktop panel before allowing scroll", count => {
  for (const values of [Array(count).fill(1), Array.from({ length: count }, (_, i) => count - i)]) {
    const dots = bubblePositions(values, 716, 190);
    expect(dots).toHaveLength(count);
    expect(dots.every(dot => dot.y + dot.r <= 190)).toBe(true);
    expect(dots.every(dot => dot.r >= 12)).toBe(true);
    expect(dots[0].r).toBeGreaterThanOrEqual(20);
  }
});

it.each([[290, 185], [500, 110], [716, 190]])("keeps dense bubbles reachable within width %i", (width, height) => {
  const values = Array.from({ length: 100 }, (_, i) => Math.ceil(1000 / (i + 1)));
  const dots = bubblePositions(values, width, height);
  expect(dots).toHaveLength(values.length);
  dots.forEach(({ x, y, r }, i) => {
    expect(x - r).toBeGreaterThanOrEqual(0);
    expect(x + r).toBeLessThanOrEqual(width);
    expect(y - r).toBeGreaterThanOrEqual(0);
    expect(dots.slice(0, i).every(d => Math.hypot(d.x - x, d.y - y) > d.r + r)).toBe(true);
  });
});

it("handles no usage, a hidden panel and a single employee", () => {
  expect(bubblePositions([], 720, 190)).toEqual([]);
  expect(bubblePositions([8], 0, 0)).toEqual([]);
  expect(bubblePositions([1], 600, 300)).toEqual([{ x: 300, y: 150, r: 84 }]);
});

it("distinguishes missing approval from negative and positive replies", () => {
  expect(new Set([null, 0, 0.8, 1].map(bubbleColor)).size).toBe(4);
});
