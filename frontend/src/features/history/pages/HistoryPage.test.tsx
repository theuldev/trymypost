import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { HistoryPage } from "./HistoryPage";

const historyMocks = vi.hoisted(() => ({
  list: vi.fn(),
  usageSummary: vi.fn(),
  delete: vi.fn(),
  toggleFavorite: vi.fn(),
  updateTags: vi.fn(),
}));

vi.mock("@/services/posts", () => ({
  postsApi: {
    list: historyMocks.list,
    usageSummary: historyMocks.usageSummary,
    delete: historyMocks.delete,
    toggleFavorite: historyMocks.toggleFavorite,
    updateTags: historyMocks.updateTags,
  },
}));

function renderHistoryPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });

  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <HistoryPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("HistoryPage request errors", () => {
  beforeEach(() => {
    historyMocks.list.mockReset();
    historyMocks.usageSummary.mockReset().mockResolvedValue({ posts_with_usage: 0 });
    historyMocks.delete.mockReset();
    historyMocks.toggleFavorite.mockReset();
    historyMocks.updateTags.mockReset();
  });

  it("shows a recoverable error when history cannot load", async () => {
    historyMocks.list
      .mockRejectedValueOnce(new Error("service unavailable"))
      .mockResolvedValueOnce({ items: [], total: 0 });

    renderHistoryPage();

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Não foi possível carregar os dados",
    );

    fireEvent.click(screen.getByRole("button", { name: "Tentar novamente" }));

    expect(await screen.findByText("Nenhuma geração encontrada.")).toBeInTheDocument();
    expect(historyMocks.list).toHaveBeenCalledTimes(2);
  });
});
