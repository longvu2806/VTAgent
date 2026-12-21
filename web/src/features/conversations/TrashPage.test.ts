import { describe, expect, it } from "vitest";
import { purgeText } from "./TrashPage";

const DAY = 24 * 60 * 60 * 1000;
const NOW = Date.parse("2026-12-21T10:00:00Z");

describe("purgeText", () => {
  it("counts whole days left, rounding up", () => {
    expect(purgeText(new Date(NOW + 30 * DAY).toISOString(), NOW)).toBe("Tự xóa sau 30 ngày");
    expect(purgeText(new Date(NOW + 2.5 * DAY).toISOString(), NOW)).toBe("Tự xóa sau 3 ngày");
  });

  it("says today on the last day", () => {
    expect(purgeText(new Date(NOW + 3 * 60 * 60 * 1000).toISOString(), NOW)).toBe("Tự xóa trong hôm nay");
  });
});
