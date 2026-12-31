import { expect, test } from 'vitest'
import { response, type Filter } from './equaliser.ts'

test('the curve is the same as in equaliser.py', () => {
  const filters: Filter[] = [{ kind: 'LSC', f: 105, gain: 6.5, q: 0.7 }, { kind: 'PK', f: 125, gain: -2.7, q: 0.55 }, { kind: 'HSC', f: 10000, gain: -3.1, q: 0.7 }]
  ;[[30, 5.961], [125, -0.478], [1000, -0.136], [12000, -2.284]].forEach(([hertz, db]) => expect(response(filters, hertz!)).toBeCloseTo(db!, 2))
})
