export type Filter = { kind: 'PK' | 'LSC' | 'HSC'; f: number; gain: number; q: number }
export type Headphone = { name: string; by: string; filters: Filter[] }
export type Eq = { on: boolean; preset: string; gains: number[]; headphone: Headphone | null }

export const BANDS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
const RATE = 48000

/** How much the filters change one frequency, in dB. The same sums as in equaliser.py, to draw the curve while you drag. */
export function response(filters: Filter[], hertz: number): number {
  const w = (2 * Math.PI * hertz) / RATE
  const size = ([a, b, c]: number[]) => Math.hypot(a! + b! * Math.cos(w) + c! * Math.cos(2 * w), b! * Math.sin(w) + c! * Math.sin(2 * w))
  let total = 0
  for (const { kind, f, gain, q } of filters) {
    const a = 10 ** (gain / 40)
    const at = (2 * Math.PI * Math.min(f, RATE * 0.49)) / RATE
    const cos = Math.cos(at)
    const alpha = Math.sin(at) / (2 * q)
    const s = kind === 'HSC' ? -1 : 1
    const r = 2 * Math.sqrt(a) * alpha
    const [top, low] = kind === 'PK'
      ? [[1 + alpha * a, -2 * cos, 1 - alpha * a], [1 + alpha / a, -2 * cos, 1 - alpha / a]]
      : [
          [a * (a + 1 - s * (a - 1) * cos + r), s * 2 * a * (a - 1 - s * (a + 1) * cos), a * (a + 1 - s * (a - 1) * cos - r)],
          [a + 1 + s * (a - 1) * cos + r, -s * 2 * (a - 1 + s * (a + 1) * cos), a + 1 + s * (a - 1) * cos - r],
        ]
    total += 20 * Math.log10(size(top) / size(low))
  }
  return total
}

export const filtersOf = (eq: Eq): Filter[] => [...(eq.headphone?.filters ?? []), ...eq.gains.map((gain, i): Filter => ({ kind: 'PK', f: BANDS[i]!, gain, q: 1.41 }))]

/** Points from 20 Hz to 20 kHz, evenly spaced for the ear. */
export const curve = (filters: Filter[], points = 120) => Array.from({ length: points + 1 }, (_, i) => response(filters, 20 * 1000 ** (i / points)))
