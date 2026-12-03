import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import type { QuizPhase } from "../lib/quizPractice.ts";
import { STAGE_LEFT, STAGE_RIGHT, STAGE_TOP } from "../lib/safeArea.ts";
import { studyItem } from "../test/studyItemFixture.ts";
import { PracticeBand } from "./PracticeBand.tsx";

function markup(
  presentation: "mobile" | "desktop",
  {
    phase = "prompt",
    handwritingEnabled = false,
    synonyms = [],
  }: { phase?: QuizPhase; handwritingEnabled?: boolean; synonyms?: string[] } = {},
): string {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <PracticeBand
        presentation={presentation}
        item={studyItem({ synonyms })}
        title="Review"
        band="from-slate-800"
        practice={false}
        phase={phase}
        progress={{
          itemCount: 3,
          grades: [],
          done: 0,
          remaining: 3,
          accuracy: 100,
          showAccuracy: true,
        }}
        playerOn={false}
        onTogglePlayer={vi.fn()}
        canRollback={false}
        onRollback={vi.fn()}
        onExit={vi.fn()}
        handwritingEnabled={handwritingEnabled}
        onHandwritingEnabledChange={vi.fn()}
      />
    </QueryClientProvider>,
  );
}

describe("PracticeBand", () => {
  it("pads the mobile band from the shared top and horizontal inset constants", () => {
    const html = markup("mobile");

    expect(html).toContain(STAGE_TOP);
    expect(html).toContain(STAGE_LEFT);
    expect(html).toContain(STAGE_RIGHT);
  });

  it("leaves the desktop band without viewport insets", () => {
    expect(markup("desktop")).not.toContain("env(safe-area-inset-");
  });

  it("keeps the answer cards at the reveal when handwriting is off", () => {
    const html = markup("desktop", { phase: "revealed" });

    expect(html).toContain("學");
  });

  it("hides the flip cards during the handwriting comparison but keeps pinyin and meaning", () => {
    const html = markup("desktop", { phase: "revealed", handwritingEnabled: true });

    expect(html).not.toContain("學");
    expect(html).not.toContain(">?<");
    expect(html).toContain("estudar");
  });

  it("hides the flip cards at an early peek but keeps pinyin and meaning", () => {
    const html = markup("desktop", { phase: "peek", handwritingEnabled: true });

    expect(html).not.toContain("學");
    expect(html).not.toContain(">?<");
    expect(html).toContain("estudar");
  });

  it("renders the fixed three-line meaning block in every phase, presentation and synonym case", () => {
    for (const presentation of ["mobile", "desktop"] as const) {
      for (const phase of ["info", "prompt", "peek", "revealed"] as const) {
        for (const synonyms of [[], ["manual"]]) {
          expect(markup(presentation, { phase, synonyms })).toContain("practice-meaning flex");
        }
      }
    }
  });

  it("clamps definitions to two lines and renders one chip row when synonyms exist", () => {
    for (const presentation of ["mobile", "desktop"] as const) {
      const html = markup(presentation, { synonyms: ["manual", "artesanal"] });

      expect(html).toContain("practice-meaning flex");
      expect(html).toContain("line-clamp-2");
      expect(html).toContain("practice-meaning-chips");
      expect(html).toContain("manual");
      expect(html).toContain("artesanal");
    }
  });

  it("clamps definitions to three lines and renders no chip row without synonyms", () => {
    for (const presentation of ["mobile", "desktop"] as const) {
      const html = markup(presentation);

      expect(html).toContain("practice-meaning flex");
      expect(html).toContain("line-clamp-3");
      expect(html).not.toContain("practice-meaning-chips");
    }
  });
});
