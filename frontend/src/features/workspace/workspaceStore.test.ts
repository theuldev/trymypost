import { describe, expect, it } from 'vitest'
import { createWorkspace, serializeWorkspace } from './workspaceStore'

describe('workspace tabs', () => {
  it('isolates history and route state, including background navigation', () => {
    const ws = createWorkspace({ initialPath: '/playground' })
    const first = ws.getState().activeId
    ws.navigate(first, '/topics', { draft: 'one' })
    const second = ws.open('/emails')
    ws.navigate(first, '/topics/results', { result: 42 })
    expect(ws.getState().activeId).toBe(second)
    expect(ws.current(second).pathname).toBe('/emails')
    ws.go(first, -1)
    expect(ws.current(first).state).toEqual({ draft: 'one' })
    ws.navigate(first, '/history')
    ws.go(first, 1)
    expect(ws.current(first).pathname).toBe('/history')
    expect(ws.current(second).pathname).toBe('/emails')
  })

  it('keeps closed drafts for reopening, preserves order and replaces the last tab', () => {
    const ws = createWorkspace({ initialPath: '/playground' })
    const first = ws.getState().activeId
    const second = ws.open('/emails')
    const third = ws.open('/settings')
    ws.reorder(third, first)
    expect(ws.getState().tabs.map(t => t.id)).toEqual([third, first, second])
    ws.reorder(third, second)
    expect(ws.getState().tabs.map(t => t.id)).toEqual([first, second, third])
    ws.close(first)
    expect(ws.getState().activeId).toBe(third)
    ws.reopen()
    expect(ws.getState().activeId).toBe(first)
    ws.close(first)
    ws.close(second)
    ws.close(third)
    expect(ws.getState().tabs).toHaveLength(1)
    expect(ws.current(ws.getState().activeId).pathname).toBe('/playground')
  })

  it('restores safe metadata without persisting private route state', () => {
    const ws = createWorkspace({ initialPath: '/business' })
    const id = ws.open('/settings/providers')
    ws.navigate(id, '/settings/providers', { secret: 'private' }, true)
    const saved = serializeWorkspace(ws.getState())
    expect(saved).not.toContain('private')
    const restored = createWorkspace({ initialPath: '/', saved })
    expect(restored.current(restored.getState().activeId).pathname).toBe('/settings/providers')
    expect(restored.getState().tabs).toHaveLength(2)
    const linked = createWorkspace({ initialPath: '/emails/history/7', saved })
    expect(linked.current(linked.getState().activeId).pathname).toBe('/emails/history/7')
    for (const corrupt of ['oops', '{"version":1,"tabs":[null]}', '{"version":1,"tabs":[{"path":"https://bad.test"}]}']) {
      const safe = createWorkspace({ initialPath: '/playground', saved: corrupt })
      expect(safe.current(safe.getState().activeId).pathname).toBe('/playground')
    }
  })

  it('restores the selected tab when several tabs share the current route', () => {
    const ws = createWorkspace({ initialPath: '/playground' })
    const second = ws.open('/playground')
    const saved = serializeWorkspace(ws.getState())
    expect(createWorkspace({ initialPath: '/playground', saved }).getState().activeId).toBe(second)
  })

  it('allows a retained closed page to finish its redirect before being reopened', () => {
    const ws = createWorkspace({ initialPath: '/emails/results' })
    const first = ws.getState().activeId
    ws.close(first)
    const active = ws.getState().activeId
    ws.navigate(first, '/emails', undefined, true)
    expect(ws.getState().activeId).toBe(active)
    ws.reopen()
    expect(ws.current(first).pathname).toBe('/emails')
  })
})
