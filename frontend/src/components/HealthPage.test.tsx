import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { HealthPage } from "./HealthPage";

afterEach(() => {
  cleanup();
});

describe("HealthPage", () => {
  it("shows readiness when the API and SQLite respond", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(
          JSON.stringify({
            status: "ready",
            dependencies: { sqlite: "ready" },
          }),
          {
            status: 200,
            headers: { "Content-Type": "application/json" },
          },
        ),
      ),
    );

    render(<HealthPage />);

    expect(await screen.findByRole("status")).toHaveTextContent("API ready");
    expect(screen.getByTestId("dependency-status")).toHaveTextContent(
      "SQLite readiness verified",
    );
  });

  it("shows a useful message when the API cannot be reached", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new TypeError("Failed to fetch")),
    );

    render(<HealthPage />);

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Failed to fetch",
    );
  });
});
