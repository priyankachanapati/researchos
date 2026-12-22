import { describe, expect, it } from "vitest";
import { projectListQuery } from "@/lib/api";
import { describeAudit, pluralize, relativeTime } from "@/lib/format";
import { LIMITS, projectFormSchema, questionFormSchema } from "@/lib/validation";

describe("validation mirrors backend limits", () => {
  const valid = { title: "Valid title", research_question: "A sufficiently long question?", description: "", domain: "ai_ml" };

  it("accepts a valid project and trims input", () => {
    const parsed = projectFormSchema.parse({ ...valid, title: "  Spaced title  " });
    expect(parsed.title).toBe("Spaced title");
  });

  it.each([
    ["title too short", { title: "ab" }],
    ["title too long", { title: "x".repeat(LIMITS.title.max + 1) }],
    ["question too short", { research_question: "short" }],
    ["question too long", { research_question: "q".repeat(LIMITS.question.max + 1) }],
    ["description too long", { description: "d".repeat(LIMITS.description.max + 1) }],
    ["unknown domain", { domain: "biology" }],
    ["whitespace-only title", { title: "     " }],
  ])("rejects %s", (_name, patch) => {
    expect(projectFormSchema.safeParse({ ...valid, ...patch }).success).toBe(false);
  });

  it("limits match the API contract", () => {
    expect(LIMITS).toEqual({ title: { min: 3, max: 200 }, description: { max: 5000 }, question: { min: 10, max: 2000 } });
    expect(questionFormSchema.safeParse({ text: "x".repeat(10) }).success).toBe(true);
  });
});

describe("format helpers", () => {
  const now = new Date("2026-12-22T12:00:00Z");
  it("formats relative time", () => {
    expect(relativeTime("2026-12-22T11:59:30Z", now)).toBe("just now");
    expect(relativeTime("2026-12-22T11:55:00Z", now)).toBe("5 minutes ago");
    expect(relativeTime("2026-12-21T12:00:00Z", now)).toBe("yesterday");
  });

  it("pluralizes", () => {
    expect(pluralize(1, "project")).toBe("1 project");
    expect(pluralize(3, "project")).toBe("3 projects");
  });

  it("describes audit entries only from the recorded diff", () => {
    expect(describeAudit({ action: "insert", entity_type: "projects", diff: {} })).toBe("Created project");
    expect(
      describeAudit({ action: "update", entity_type: "projects", diff: { status: { old: "draft", new: "archived" } } }),
    ).toBe("Changed status to archived");
    expect(
      describeAudit({ action: "update", entity_type: "projects", diff: { title: {}, description: {} } }),
    ).toBe("Updated title, description");
    expect(describeAudit({ action: "insert", entity_type: "research_questions", diff: { new: { version: 1 } } })).toBe(
      "Added research question",
    );
    expect(describeAudit({ action: "insert", entity_type: "research_questions", diff: { new: { version: 3 } } })).toBe(
      "Revised research question to v3",
    );
  });

  it("builds list query strings with repeated status params", () => {
    expect(projectListQuery({})).toBe("");
    expect(projectListQuery({ statuses: ["draft", "archived"], q: " rag ", limit: 24, offset: 0 })).toBe(
      "?status=draft&status=archived&q=rag&limit=24&offset=0",
    );
  });
});
