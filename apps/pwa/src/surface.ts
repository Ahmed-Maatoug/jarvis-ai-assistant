/* Which surface is this — a television, or something you can touch?

   Explicit beats clever here: typing a URL on a TV remote is painful enough
   that `/tv` is offered as a path, but a mis-detected TV mode on a phone would
   be far more annoying than a mis-detected phone on a TV. So detection only
   ever *suggests*; the URL decides. */

export type Surface = 'tv' | 'console'

export function detectSurface(): Surface {
  const path = location.pathname.replace(/\/+$/, '')
  if (path === '/tv' || new URLSearchParams(location.search).has('tv')) return 'tv'
  if (localStorage.getItem('jarvis.surface') === 'tv') return 'tv'
  return 'console'
}

/** A large screen with no touch support is probably a television. */
export function looksLikeTv(): boolean {
  const big = Math.max(window.innerWidth, window.innerHeight) >= 1600
  const noTouch = !window.matchMedia('(pointer: coarse)').matches && navigator.maxTouchPoints === 0
  return big && noTouch
}

export function applySurface(surface: Surface): void {
  document.body.dataset.surface = surface
  if (surface === 'tv') localStorage.setItem('jarvis.surface', 'tv')
  else localStorage.removeItem('jarvis.surface')
}
