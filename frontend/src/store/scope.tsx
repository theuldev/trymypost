/* eslint-disable react-refresh/only-export-components */
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { useStore, type UseBoundStore } from 'zustand'
import { createStore, type StateCreator, type StoreApi } from 'zustand/vanilla'

export function createStoreScope() {
  const stores = new Map<symbol, StoreApi<unknown>>()
  const listeners = new Set<() => void>()
  return {
    get<T>(key: symbol, initializer: StateCreator<T>): StoreApi<T> {
      if (!stores.has(key)) {
        const store = createStore(initializer)
        store.subscribe(() => listeners.forEach(listener => listener()))
        stores.set(key, store as StoreApi<unknown>)
      }
      return stores.get(key) as StoreApi<T>
    },
    isBusy: () => Array.from(stores.values()).some(store => {
      const state = store.getState() as { isGenerating?: boolean; isAnalyzing?: boolean }
      return state.isGenerating || state.isAnalyzing
    }),
    subscribe: (listener: () => void) => {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
  }
}

const ScopeContext = createContext<ReturnType<typeof createStoreScope> | null>(null)

export function useWorkspaceBusy(busy: boolean) {
  const scope = useContext(ScopeContext)
  const [key] = useState(() => Symbol())
  useEffect(() => {
    if (!scope) return
    const store = scope.get(key, () => ({ isGenerating: false }))
    store.setState({ isGenerating: busy })
    return () => store.setState({ isGenerating: false })
  }, [scope, key, busy])
}

export function StoreScopeProvider({ scope, children }: { scope: ReturnType<typeof createStoreScope>; children: ReactNode }) {
  return <ScopeContext.Provider value={scope}>{children}</ScopeContext.Provider>
}

// Static access remains available for standalone consumers/tests. Components inside
// a workspace resolve their own store instead of sharing generation state.
export function createScopedStore<T>(initializer: StateCreator<T>): UseBoundStore<StoreApi<T>> {
  const fallback = createStore(initializer)
  const key = Symbol()
  function useScopedStore<U = T>(selector: (state: T) => U = state => state as unknown as U) {
    const scope = useContext(ScopeContext)
    return useStore(scope ? scope.get(key, initializer) : fallback, selector)
  }
  return Object.assign(useScopedStore, fallback)
}
