import { describe, expect, it } from "vitest";
import { PRACTICE_GRADES, gradeByHotkey, gradeConsequence, gradeOf } from "./practiceGrades.ts";

describe("practice grade keys", () => {
  it("keeps the runner's note order and hotkeys", () => {
    expect(PRACTICE_GRADES.map((grade) => grade.key)).toEqual(["again", "hard", "good", "easy"]);
    expect(PRACTICE_GRADES.map((grade) => grade.hotkey)).toEqual(["1", "2", "3", "4"]);
  });

  it("carries bare grade labels and stage-hue bars, with no interval hint", () => {
    expect(PRACTICE_GRADES.map((grade) => grade.label)).toEqual([
      "Errei",
      "Difícil",
      "Bom",
      "Fácil",
    ]);
    expect(PRACTICE_GRADES.map((grade) => grade.barClass)).toEqual([
      "border-srs-apprentice",
      "border-srs-guru",
      "border-srs-master",
      "border-srs-enlightened",
    ]);
    for (const grade of PRACTICE_GRADES) {
      expect("hint" in grade).toBe(false);
    }
  });

  it("resolves a grade by rating and by hotkey", () => {
    expect(gradeOf("good").label).toBe("Bom");
    expect(gradeByHotkey("3")?.key).toBe("good");
    expect(gradeByHotkey("9")).toBeUndefined();
  });

  it("writes the revealed consequence as the bare chosen label", () => {
    expect(gradeConsequence("good")).toBe("Bom");
    expect(gradeConsequence("again")).toBe("Errei");
  });
});
