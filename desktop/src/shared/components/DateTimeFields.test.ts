import { describe, expect, it } from "vitest";
import { formatDate, parseDate, parseTime } from "./DateTimeFields";

describe("date and time text parsing", () => {
  it("reads dates typed in common Vietnamese forms", () => {
    expect(parseDate("17/11/2026")).toBe("2026-11-17");
    expect(parseDate("7/1/2026")).toBe("2026-01-07");
    expect(parseDate("17-11-26")).toBe("2026-11-17");
    expect(parseDate("17.11.2026")).toBe("2026-11-17");
    expect(parseDate("17112026")).toBe("2026-11-17");
  });

  it("rejects dates that do not exist", () => {
    expect(parseDate("31/02/2026")).toBe("");
    expect(parseDate("32/01/2026")).toBe("");
    expect(parseDate("abc")).toBe("");
    expect(parseDate("")).toBe("");
  });

  it("reads 24-hour times and rejects invalid ones", () => {
    expect(parseTime("9:05")).toBe("09:05");
    expect(parseTime("19:30")).toBe("19:30");
    expect(parseTime("0905")).toBe("09:05");
    expect(parseTime("19")).toBe("19:00");
    expect(parseTime("24:00")).toBe("");
    expect(parseTime("12:60")).toBe("");
    expect(parseTime("x")).toBe("");
  });

  it("formats the stored value for display", () => {
    expect(formatDate("2026-11-17")).toBe("17/11/2026");
    expect(formatDate("")).toBe("");
  });
});
