import { describe, expect, it } from "vitest";
import { passwordProblems, usernameProblem } from "./users";

describe("login rules", () => {
  it("checks user names like the server", () => {
    expect(usernameProblem("alice")).toBeNull();
    expect(usernameProblem("a.b_c-1")).toBeNull();
    expect(usernameProblem("")).toBe("required");
    expect(usernameProblem("1abc")).not.toBeNull();
    expect(usernameProblem("a b")).not.toBeNull();
    expect(usernameProblem("a".repeat(33))).not.toBeNull();
  });
  it("checks the new password and its repeat", () => {
    expect(passwordProblems("Correct-Horse-41", "Correct-Horse-41")).toEqual({});
    expect(passwordProblems("short", "short").password).toMatch(/10 characters/);
    expect(passwordProblems("Correct-Horse-41", "Correct-Horse-42")).toEqual({ repeat: "the passwords differ" });
    expect(passwordProblems("Correct\nHorse-41", "Correct\nHorse-41").password).toMatch(/control/);
  });
});
