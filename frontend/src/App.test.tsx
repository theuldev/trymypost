import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "@/App";
import { useAuthStore } from "@/features/auth/authStore";

vi.mock("@/services/auth", () => ({
  authApi: {
    me: vi.fn(async () => ({ id: "user-1", email: "ana@example.com", display_name: "Ana" })),
  },
}));

vi.mock("@/services/posts", () => ({
  settingsApi: {
    get: vi.fn(async () => ({ language: "pt-BR" })),
  },
}));

describe("migrated application routes", () => {
  beforeEach(() => {
    window.localStorage.clear();
    window.localStorage.setItem("auth_token", "test-token");
    useAuthStore.setState({ status: "checking", user: null });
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
