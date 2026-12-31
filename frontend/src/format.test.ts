import { expect, test } from 'vitest'
import { heading, lineAt, long, quality, size, time } from './format.ts'

test('times and sizes', () => {
  expect([time(0), time(65.9), time(3725)]).toEqual(['0:00', '1:05', '1:02:05'])
  expect([long(600), long(5400)]).toEqual(['10 min', '1 h 30 min'])
  expect([size(412e6), size(3.21e9), size(10)]).toEqual(['412 MB', '3.2 GB', '1 MB'])
})

test('quality', () => {
  const flac = { codec: 'flac', bit_depth: 24, sample_rate: 44100, bitrate: 1, lossless: 1 }
  expect(quality(flac)).toBe('FLAC 24/44.1')
  expect(quality({ ...flac, codec: 'mp3', lossless: 0, bitrate: 320000 })).toBe('MP3 320')
})

test('the line being sung', () => {
  const lines = [{ at: 1 }, { at: 4 }, { at: 9 }]
  expect([0, 1, 3.9, 4, 100].map((at) => lineAt(lines, at))).toEqual([-1, 0, 0, 1, 2])
  expect(lineAt([], 5)).toBe(-1)
})

test('headings match how the list is sorted', () => {
  const album = { title: 'Émile', artist: 'The Zebras', year: 1994 }
  expect(['title', 'artist', 'year', 'added'].map((s) => heading(s, album))).toEqual(['E', 'Z', '1990s', null])
  expect(heading('title', { ...album, title: '99 Red' })).toBe('#')
})
