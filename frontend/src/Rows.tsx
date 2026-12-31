import { useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'

export type Row = { key: string | number; height: number; draw: () => ReactNode }

/** Draws only the rows on the screen, so thousands of them scroll as smoothly as ten. */
export function Rows({ rows, memory }: { rows: Row[]; memory?: string }) {
  const outer = useRef<HTMLDivElement>(null)
  const [view, setView] = useState({ top: 0, height: 900 })
  const { tops, total } = useMemo(() => {
    let total = 0
    const tops = rows.map((row) => (total += row.height) - row.height)
    return { tops, total }
  }, [rows])

  useLayoutEffect(() => {
    const scroller = outer.current!.closest<HTMLElement>('.page')!
    const look = () => {
      const top = scroller.scrollTop - outer.current!.offsetTop
      // Only draw again after a real move: there are spare rows above and below.
      setView((old) =>
        Math.abs(old.top - top) > 100 || old.height !== scroller.clientHeight ? { top, height: scroller.clientHeight } : old,
      )
      if (memory) places.set(memory, scroller.scrollTop)
    }
    scroller.scrollTop = (memory && places.get(memory)) || 0
    look()
    scroller.addEventListener('scroll', look, { passive: true })
    const resized = new ResizeObserver(look)
    resized.observe(scroller)
    return () => {
      scroller.removeEventListener('scroll', look)
      resized.disconnect()
    }
  }, [memory])

  let first = 0
  while (first < rows.length && tops[first]! + rows[first]!.height < view.top - 400) first++
  let last = first
  while (last < rows.length && tops[last]! < view.top + view.height + 400) last++
  return (
    <div ref={outer} style={{ position: 'relative', height: total }}>
      {rows.slice(first, last).map((row, i) => (
        <div key={row.key} style={{ position: 'absolute', insetInline: 0, top: tops[first + i], height: row.height }}>
          {row.draw()}
        </div>
      ))}
    </div>
  )
}
const places = new Map<string, number>() // where each list was scrolled to

/** The width of an element, kept up to date. */
export function useWidth() {
  const ref = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  useLayoutEffect(() => {
    const look = () => setWidth(ref.current!.clientWidth)
    look()
    const resized = new ResizeObserver(look)
    resized.observe(ref.current!)
    return () => resized.disconnect()
  }, [])
  return [ref, width] as const
}
