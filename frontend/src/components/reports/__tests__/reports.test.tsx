import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ReportText } from "@/components/reports/report-text";
import { ApiError, apiDownload } from "@/lib/api";

describe("ReportText", () => {
  it("splits paragraphs and links numbered citations to the reference list", () => {
    render(<ReportText text={"Hybrid retrieval helps [1, 3].\n\nSecond paragraph [2] and text <b>kept</b>."} />);
    expect(screen.getAllByText(/./, { selector: "p" })).toHaveLength(2);
    expect(screen.getByRole("link", { name: "Reference 3" })).toHaveAttribute("href", "#ref-3");
    expect(screen.getByRole("link", { name: "Reference 2" })).toHaveAttribute("href", "#ref-2");
    expect(screen.getByText(/<b>kept<\/b>/)).toBeInTheDocument(); // markup is shown as text, never rendered
  });
});

describe("apiDownload", () => {
  it("sends the token and returns the file; surfaces API errors", async () => {
    process.env.NEXT_PUBLIC_API_URL = "http://api.test";
    const ok = vi.fn().mockResolvedValue(new Response("%PDF", { status: 200 }));
    const blob = await apiDownload("/v1/reports/r/export?format=pdf", async () => "tok", ok);
    expect(await blob.text()).toBe("%PDF");
    expect(ok.mock.calls[0][1].headers.Authorization).toBe("Bearer tok");
    const missing = vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: "Report not found" }), { status: 404 }));
    await expect(apiDownload("/v1/reports/x/export", async () => "tok", missing)).rejects.toEqual(new ApiError(404, "Report not found"));
    await expect(apiDownload("/v1/x", async () => null, ok)).rejects.toBeInstanceOf(ApiError);
  });
});
