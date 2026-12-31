import { useCallback, useRef } from 'react'

/** Sends one value at a time and always the newest. Without this, a fast slider could end on an older value. */
export function useLatest<T>(send: (value: T) => Promise<unknown>): (value: T) => void {
  const now = useRef(send)
  now.current = send
  const waiting = useRef<{ value: T } | null>(null)
  const busy = useRef(false)
  return useCallback((value: T) => {
    waiting.current = { value }
    if (busy.current) return
    busy.current = true
    void (async () => {
      while (waiting.current) {
        const { value } = waiting.current
        waiting.current = null
        await now.current(value)
      }
      busy.current = false
    })()
  }, [])
}
