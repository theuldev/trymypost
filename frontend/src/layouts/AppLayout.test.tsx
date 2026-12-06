import { act, fireEvent, render, screen } from '@testing-library/react';
import { lazy, StrictMode, Suspense, type ComponentType } from 'react';
import { HashRouter, Link, MemoryRouter, Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom';
import { beforeEach, expect, it, vi } from 'vitest';

import { AppLayout } from './AppLayout';
import { useUIStore } from '@/store';
import { useHistoryNavigation } from '@/hooks/useHistoryNavigation';


let resolveLazyPage: ((page: { default: ComponentType }) => void) | undefined;
const LazyPage = lazy(
  () =>
    new Promise<{ default: ComponentType }>((resolve) => {
      resolveLazyPage = resolve;
    }),
);

function LoadedPage() {
  return <h1>Página carregada</h1>;
}

beforeEach(() => {
  resolveLazyPage = undefined;
  useUIStore.setState({ appLanguage: 'pt-BR' });
});

it('keeps the desktop shell visible while a route chunk is loading', async () => {
  render(
    <MemoryRouter initialEntries={['/']}>
      <Suspense fallback={<div data-testid="unexpected-parent-fallback" />}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route index element={<LazyPage />} />
          </Route>
        </Routes>
      </Suspense>
    </MemoryRouter>,
  );

  expect(screen.queryByTestId('unexpected-parent-fallback')).not.toBeInTheDocument();
  expect(screen.getByRole('banner')).toBeInTheDocument();
  expect(screen.getByRole('main').closest('.desktop-workspace-panel')).toBeInTheDocument();
  expect(screen.getByRole('main').closest('.desktop-workspace-panel')).toHaveClass('app-route-wrapper');
  expect(screen.getByRole('complementary', { name: 'Menu principal' })).toHaveClass('app-sidebar');
  expect(document.querySelector('.app-shell')).toBeInTheDocument();
  expect(screen.getByRole('status')).toHaveTextContent('Carregando página...');

  await act(async () => {
    resolveLazyPage?.({ default: LoadedPage });
  });

  expect(await screen.findByRole('heading', { name: 'Página carregada' })).toBeInTheDocument();
});

// The shell no longer shows back/forward buttons (Linear relies on the browser's); these
// test-only controls drive the same history provider the pages' navigation guards use.
function HistoryControls() {
  const history = useHistoryNavigation();
  return <>
    <button type="button" disabled={!history?.canGoBack} onClick={() => history?.go(-1)}>Voltar</button>
    <button type="button" disabled={!history?.canGoForward} onClick={() => history?.go(1)}>Avançar</button>
  </>;
}

function NavigationPage() {
  const location = useLocation();
  const navigate = useNavigate();
  return <>
    <HistoryControls />
    <output aria-label="Current page">{location.pathname}:{location.state?.topic}</output>
    <Link to="/topics/results" state={{ topic: 'Saved topic' }}>Open topics</Link>
    <Link to="/calendar">Open calendar</Link>
    <Link to="/settings" replace>Replace page</Link>
    <button onClick={() => navigate(-1)}>External back</button>
    <button onClick={() => navigate(1)}>External forward</button>
  </>;
}

function mountNavigation(initialEntry = '/playground') {
  render(<StrictMode><MemoryRouter initialEntries={[initialEntry]}>
    <Routes><Route element={<AppLayout />}>
      <Route path="/" element={<Navigate to="/playground" replace />} />
      <Route path="*" element={<NavigationPage />} />
    </Route></Routes>
  </MemoryRouter></StrictMode>);
}

it('disables both history controls on a direct entry, including after a redirect', () => {
  mountNavigation('/');
  expect(screen.getByRole('status', { name: 'Current page' })).toHaveTextContent('/playground:');
  expect(screen.getByRole('button', { name: 'Voltar' })).toBeDisabled();
  expect(screen.getByRole('button', { name: 'Avançar' })).toBeDisabled();
});

it('traverses visited pages with their state and drops the forward branch on a new visit', () => {
  mountNavigation();
  fireEvent.click(screen.getByRole('link', { name: 'Open topics' }));
  expect(screen.getByRole('button', { name: 'Voltar' })).toBeEnabled();
  expect(screen.getByRole('button', { name: 'Avançar' })).toBeDisabled();
  fireEvent.click(screen.getByRole('link', { name: 'Open calendar' }));
  fireEvent.click(screen.getByRole('button', { name: 'Voltar' }));
  expect(screen.getByRole('status', { name: 'Current page' })).toHaveTextContent('/topics/results:Saved topic');
  fireEvent.click(screen.getByRole('button', { name: 'Voltar' }));
  expect(screen.getByRole('status', { name: 'Current page' })).toHaveTextContent('/playground:');
  expect(screen.getByRole('button', { name: 'Voltar' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Avançar' }));
  expect(screen.getByRole('status', { name: 'Current page' })).toHaveTextContent('/topics/results:Saved topic');
  fireEvent.click(screen.getByRole('button', { name: 'Avançar' }));
  expect(screen.getByRole('status', { name: 'Current page' })).toHaveTextContent('/calendar:');
  fireEvent.click(screen.getByRole('button', { name: 'Voltar' }));
  fireEvent.click(screen.getByRole('link', { name: 'Novo post' }));
  expect(screen.getByRole('button', { name: 'Avançar' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Voltar' }));
  expect(screen.getByRole('status', { name: 'Current page' })).toHaveTextContent('/topics/results:Saved topic');
});

it('replaces entries without adding a history step and follows external traversal', () => {
  mountNavigation();
  fireEvent.click(screen.getByRole('link', { name: 'Open topics' }));
  fireEvent.click(screen.getByRole('link', { name: 'Replace page' }));
  fireEvent.click(screen.getByRole('button', { name: 'External back' }));
  expect(screen.getByRole('status', { name: 'Current page' })).toHaveTextContent('/playground:');
  expect(screen.getByRole('button', { name: 'Voltar' })).toBeDisabled();
  expect(screen.getByRole('button', { name: 'Avançar' })).toBeEnabled();
  fireEvent.click(screen.getByRole('button', { name: 'External forward' }));
  expect(screen.getByRole('status', { name: 'Current page' })).toHaveTextContent('/settings:');
  expect(screen.getByRole('button', { name: 'Avançar' })).toBeDisabled();
});

it('serializes native history requests until the router finishes the first traversal', async () => {
  window.history.replaceState({}, '', '#/settings');
  render(<HashRouter><Routes><Route element={<AppLayout />}>
    <Route path="*" element={<NavigationPage />} />
  </Route></Routes></HashRouter>);
  fireEvent.click(screen.getByRole('link', { name: 'Open topics' }));
  const go = vi.spyOn(window.history, 'go');
  act(() => {
    screen.getByRole('button', { name: 'Voltar' }).click();
    screen.getByRole('button', { name: 'Voltar' }).click();
  });
  expect(go).toHaveBeenCalledTimes(1);
  expect(await screen.findByRole('status', { name: 'Current page' })).toBeInTheDocument();
  await vi.waitFor(() => expect(screen.getByRole('status', { name: 'Current page' })).toHaveTextContent('/settings:'));
  expect(screen.getByRole('button', { name: 'Voltar' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Avançar' }));
  await vi.waitFor(() => expect(screen.getByRole('status', { name: 'Current page' })).toHaveTextContent('/topics/results:Saved topic'), { timeout: 4000 });
});
