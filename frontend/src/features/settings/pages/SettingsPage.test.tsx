import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AppSettings } from "@/types";
import SettingsPage from "./SettingsPage";

const settingsMocks = vi.hoisted(() => ({
  get: vi.fn(),
  update: vi.fn(),
  selectCredential: vi.fn(),
  deleteCredential: vi.fn(),
  ragStatus: vi.fn(),
  ragList: vi.fn(),
}));

vi.mock("@/services/posts", () => ({
  settingsApi: {
    get: settingsMocks.get,
    update: settingsMocks.update,
    selectCredential: settingsMocks.selectCredential,
    deleteCredential: settingsMocks.deleteCredential,
  },
  ragApi: {
    status: settingsMocks.ragStatus,
    list: settingsMocks.ragList,
  },
}));

const settingsResponse: AppSettings = {
  id: "settings-id",
  provider: "GOOGLE",
  model_name: "gemini-current",
  api_key_configured: true,
  api_key_reference: "active-reference",
  api_key_options: [
    { reference: "active-reference", source: "desktop", selected: true },
    { reference: "legacy-reference", source: "legacy", selected: false },
  ],
  embedding_api_key_configured: false,
  embedding_api_key_reference: null,
  embedding_api_key_options: [],
  tavily_api_key_configured: false,
  tavily_api_key_reference: null,
  tavily_api_key_options: [],
  temperature: 0.7,
  language: "pt-BR",
  image_provider: "NONE",
  image_model: "",
  image_api_key_configured: false,
  image_api_key_reference: null,
  image_api_key_options: [],
  guidelines: "",
  updated_at: "2026-10-31T12:00:00Z",
};

function renderSettingsPage(path = '/settings/providers') {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[path]}>
        <Routes><Route path="/settings/:section" element={<SettingsPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("SettingsPage secure credentials", () => {
  beforeEach(() => {
    settingsMocks.get.mockReset().mockResolvedValue(settingsResponse);
    settingsMocks.update.mockReset().mockResolvedValue(settingsResponse);
    settingsMocks.selectCredential.mockReset().mockResolvedValue(settingsResponse);
    settingsMocks.deleteCredential.mockReset().mockResolvedValue({ deleted: true });
    settingsMocks.ragStatus.mockReset().mockResolvedValue({ available: false });
    settingsMocks.ragList.mockReset().mockResolvedValue([]);
  });

  it("keeps credential inputs blank and lets the user select a legacy credential", async () => {
    renderSettingsPage();

    const providerKey = await screen.findByPlaceholderText("Nova chave de API para GOOGLE");
    expect(providerKey).toHaveValue("");
    expect(await screen.findByText("Chave em uso · neste dispositivo")).toBeInTheDocument();
    expect(await screen.findByText("Outra chave salva · instalação anterior")).toBeInTheDocument();
    const providerField = screen.getByText("Provedor IA");
    expect(providerField.compareDocumentPosition(providerKey) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(providerKey.compareDocumentPosition(screen.getByText("Modelo")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Usar esta chave" }));
    await waitFor(() =>
      expect(settingsMocks.selectCredential).toHaveBeenCalledWith(
        "api_key",
        "legacy-reference",
      ),
    );
  });

  it("clears a typed replacement after save and does not render a stored secret", async () => {
    renderSettingsPage();
    const providerKey = await screen.findByPlaceholderText("Nova chave de API para GOOGLE");
    fireEvent.change(providerKey, { target: { value: "secret-marker-never-rendered" } });
    fireEvent.click(screen.getByRole("button", { name: "Salvar Alterações" }));

    expect(await screen.findByPlaceholderText("Nova chave de API para GOOGLE")).toHaveValue("");
    expect(screen.queryByText("secret-marker-never-rendered")).not.toBeInTheDocument();
    expect(settingsMocks.update).toHaveBeenCalledWith(
      expect.objectContaining({ api_key: "secret-marker-never-rendered" }),
    );
  });

  it('shows one settings section at a time', async () => {
    renderSettingsPage('/settings/guidelines');
    expect(await screen.findByRole('navigation', { name: 'Seções das configurações' })).toBeInTheDocument();
    expect(screen.getByText(/Diretrizes Globais de Geração/)).toBeInTheDocument();
    expect(screen.queryByText('Provedor IA')).not.toBeInTheDocument();
  });

  it('uses a default model for fixed providers and a blank model for OpenRouter', async () => {
    renderSettingsPage();
    await screen.findByText('gemini-current');
    fireEvent.click(screen.getByRole('combobox', { name: /Google AI/ }));
    fireEvent.click(screen.getByRole('option', { name: /OpenAI/ }));
    expect(screen.getAllByRole('combobox').map((element) => element.textContent)).toContain('GPT-4.1 Mini (Rápido)');
    fireEvent.click(screen.getByRole('combobox', { name: /OpenAI \(GPT\)/ }));
    fireEvent.click(screen.getByRole('option', { name: 'OpenRouter' }));
    expect(screen.getByPlaceholderText(/inclusionai/)).toHaveValue('');
    expect(screen.getByRole('button', { name: 'Salvar Alterações' })).toBeDisabled();
    expect(screen.getByText('Configure a chave de API do provedor para usar a IA.')).toBeInTheDocument();
  });

  it('saves only the guidelines section', async () => {
    renderSettingsPage('/settings/guidelines');
    await screen.findByText(/Diretrizes Globais de Geração/);
    await waitFor(() => expect(screen.getByRole('button', { name: 'Salvar Alterações' })).toBeEnabled());
    fireEvent.click(screen.getByRole('button', { name: 'Salvar Alterações' }));
    await waitFor(() => expect(settingsMocks.update).toHaveBeenCalledWith({ guidelines: '' }));
  });

  it('warns before leaving a section with unsaved changes', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    renderSettingsPage('/settings/providers');
    const providerKey = await screen.findByPlaceholderText('Nova chave de API para GOOGLE');
    fireEvent.change(providerKey, { target: { value: 'pending-key' } });
    fireEvent.click(screen.getByRole('button', { name: 'Currículo' }));
    expect(confirm).toHaveBeenCalled();
    expect(screen.getByText('Provedor IA')).toBeInTheDocument();
    confirm.mockRestore();
  });
});
