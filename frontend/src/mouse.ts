import { useEffect, useRef } from 'react'

/** The two buttons on the side of a mouse: back and forward, as in a browser. */
export function useSideButtons(back: () => void, forward: () => void) {
  const now = useRef({ back, forward })
  now.current = { back, forward }
  useEffect(() => {
    const press = (e: MouseEvent) => {
      if (e.button !== 3 && e.button !== 4) return
      e.preventDefault() // or the window would also try to leave the page
      if (e.type === 'mouseup' && !document.querySelector('.dialog-back')) e.button === 3 ? now.current.back() : now.current.forward()
    }
    window.addEventListener('mousedown', press)
    window.addEventListener('mouseup', press)
    return () => { window.removeEventListener('mousedown', press); window.removeEventListener('mouseup', press) }
  }, [])
}
