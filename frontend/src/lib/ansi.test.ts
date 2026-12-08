import { describe, expect, it } from "vitest";
import { stripAnsi } from "./ansi";

describe("stripAnsi", () => {
  it("removes charbench colour codes with or without the ESC byte", () => {
    expect(stripAnsi("\x1b[33m09:17:12  \x1b[m[8/8]       130")).toBe("09:17:12  [8/8]       130");
    expect(stripAnsi("[33m09:17:38  [m[8/8]  29879")).toBe("09:17:38  [8/8]  29879");
    expect(stripAnsi("[31;1mjava.sql.SQLException: ORA-00001")).toBe("java.sql.SQLException: ORA-00001");
  });
  it("keeps the users column and other brackets", () => {
    expect(stripAnsi("[8/8] [x] (SOE.ORDER_PK)")).toBe("[8/8] [x] (SOE.ORDER_PK)");
  });
});
