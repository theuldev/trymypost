import { createContext, useContext } from 'react'

/** DOM nodes in the panel header where the active page can render its title and actions. */
export interface HeaderSlots {
  title: HTMLElement | null
  actions: HTMLElement | null
}

export const HeaderSlotsContext = createContext<HeaderSlots | null>(null)

export function useHeaderSlots() {
  return useContext(HeaderSlotsContext)
}
