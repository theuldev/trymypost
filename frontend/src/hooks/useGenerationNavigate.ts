import { useCallback, useEffect, useLayoutEffect, useRef } from 'react'
import { useLocation, useNavigate, type NavigateOptions, type To } from 'react-router-dom'

// A background completion must not replace the page the user is working on.
export function useGenerationNavigate() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const owner = useRef(pathname)
  const current = useRef({ pathname, navigate })
  useLayoutEffect(() => { current.current = { pathname, navigate } }, [pathname, navigate])
  const pending = useRef<{ to: To; options?: NavigateOptions } | null>(null)

  useEffect(() => {
    if (pathname === owner.current && pending.current) {
      const destination = pending.current
      pending.current = null
      void navigate(destination.to, destination.options)
    }
  }, [pathname, navigate])

  return useCallback((to: To, options?: NavigateOptions) => {
    if (current.current.pathname === owner.current) {
      void current.current.navigate(to, options)
    } else {
      pending.current = { to, options }
    }
  }, [])
}
