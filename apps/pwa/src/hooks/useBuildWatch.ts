import { useEffect, useRef } from 'react'

/* Reload when the server has a newer console build.

   The console is an installed PWA, so its service worker keeps serving the
   cached bundle after core has been updated — new features look like they were
   never built. Rather than expecting anyone to remember a hard refresh, the
   page notices the mismatch and replaces itself.

   Caches are cleared and the service worker unregistered first, otherwise the
   reload just serves the same stale bundle again. */

const POLL_MS = 30_000

export function useBuildWatch() {
  const initial = useRef<string | null>(null)
  const reloading = useRef(false)

  useEffect(() => {
    let cancelled = false

    const check = async () => {
      if (cancelled || reloading.current) return
      try {
        const res = await fetch('/admin/version', { cache: 'no-store' })
        if (!res.ok) return
        const { build } = (await res.json()) as { build: string }
        if (!build) return

        if (initial.current === null) {
          initial.current = build
          return
        }
        if (build !== initial.current) {
          reloading.current = true
          try {
            const regs = await navigator.serviceWorker?.getRegistrations?.()
            await Promise.all((regs ?? []).map((r) => r.unregister()))
            const keys = await caches?.keys?.()
            await Promise.all((keys ?? []).map((k) => caches.delete(k)))
          } catch {
            /* best effort — reload regardless */
          }
          location.reload()
        }
      } catch {
        /* core unreachable; try again next tick */
      }
    }

    void check()
    const id = setInterval(check, POLL_MS)
    return () => {
      cancelled = true
      clearInterval(id)
    }
  }, [])
}
