import { describe, expect, it } from "vitest";
import { clock, column, niceMax, timeTicks } from "./chart";

describe("chart helpers", () => {
  it("rounds the y axis up and starts at 0", () => {
    expect(niceMax(1317)).toEqual({ max: 1500, ticks: [0, 500, 1000, 1500], peak: 1317 });
    expect(niceMax(0)).toEqual({ max: 1, ticks: [0, 1], peak: 0 });
  });
  it("shows the server clock", () => {
    const t = Date.UTC(2026, 11, 8, 14, 17, 38) / 1000;
    expect(clock(t, -5 * 3600, true)).toBe("09:17:38");
    expect(clock(t, 0)).toBe("14:17");
  });
  it("puts time ticks on round server-clock values", () => {
    const t0 = Date.UTC(2026, 11, 8, 9, 17, 11) / 1000;
    const ticks = timeTicks(t0, t0 + 1800, 0, 6);
    expect(ticks.map((t) => clock(t, 0))).toEqual(["09:20", "09:25", "09:30", "09:35", "09:40", "09:45"]);
  });
  it("reads one column of the stats rows", () => {
    expect(column(["t", "tps", "tpm"], [[1, 10, 600], [2, 12, 1320]], "tpm")).toEqual([[1, 600], [2, 1320]]);
    expect(column(["t"], [[1]], "nope")).toEqual([]);
  });
});
