interface Dot { x: number; y: number; r: number }

export function bubbleColor(rating: number | null) {
  if (rating === null) return "var(--al-muted)";
  return rating === 1 ? "var(--al-teal)" : rating >= 0.8 ? "var(--al-blue)" : "var(--al-amber)";
}

/** Positive usage counts, sorted busiest first. Shrink the whole cloud before scrolling. */
export function bubblePositions(values: number[], width: number, height: number): Dot[] {
  if (!values.length || width < 24 || height < 24) return [];
  const peak = Math.min(84, Math.max(5, width * 0.16), height * 0.42);
  for (let r = peak; r > 20; r *= 0.9) {
    const dots = pack(values, width, height, r, false);
    if (dots.length === values.length) return dots;
  }
  return pack(values, width, height, Math.min(peak, 20), true);
}

function pack(values: number[], width: number, height: number, peak: number, scroll: boolean) {
  const gap = 6;
  const cx = width / 2;
  const cy = height / 2;
  const dots: Dot[] = [{ x: cx, y: cy, r: peak }];
  let bottom = cy + peak;
  for (const uses of values.slice(1)) {
    const r = Math.max(Math.min(12, peak), peak * Math.sqrt(uses / values[0]));
    // Scan the upper and lower contours. Prefer the visible area, then grow downwards.
    let best = { x: cx, y: bottom + gap + r, r };
    let score = Infinity;
    for (let x = r + 3; x <= width - r - 3; x += 4) {
      const axis = Math.max(r + 3, Math.min(height - r - 3, cy - (x - cx) * 0.25));
      let above = axis;
      let below = axis;
      for (const dot of dots) {
        const dy2 = (dot.r + r + gap) ** 2 - (x - dot.x) ** 2;
        if (dy2 <= 0) continue;
        const dy = Math.sqrt(dy2);
        above = Math.min(above, dot.y - dy);
        below = Math.max(below, dot.y + dy);
      }
      for (const y of [above, below]) {
        if (y < r + 3) continue;
        const cost = (x - cx) ** 2 + 2 * (y - axis) ** 2
          + (y + r + 3 > height ? width ** 2 + height ** 2 : 0);
        if (cost >= score) continue;
        score = cost;
        best = { x, y, r };
      }
    }
    if (!scroll && best.y + r > height) break;
    dots.push(best);
    bottom = Math.max(bottom, best.y + r);
  }
  return dots;
}
