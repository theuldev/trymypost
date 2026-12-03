import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "@/App";

vi.mock("@/services/posts", () => ({
  settingsApi: {
    get: vi.fn(async () => ({ language: "pt-BR" })),
  },
}));

describe("migrated application routes", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.history.replaceState(null, '', '/');
  });

  it("renders the existing playground inside the application shell", async () => {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={client}>
          <App />
      </QueryClientProvider>,
    );

    expect(
      await screen.findByRole(
        "heading",
        { name: "Novo Post" },
        { timeout: 5000 },
      ),
    ).toBeInTheDocument();
  });
});
