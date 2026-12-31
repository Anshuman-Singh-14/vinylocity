import { expect, test } from 'vitest'
import type { Found } from './api.ts'
import { albums, read } from './copies.ts'

const copy = (folder: string, songs = 12, username = folder): Found => ({
  username, folder, name: folder.split('\\').at(-1)!, size: 1, lossless: true, format: 'FLAC', bit_depth: 16, sample_rate: 44100, bitrate: null,
  free: true, waiting: 0, speed: 1, files: Array.from({ length: songs }, (_, i) => ({ filename: `${i}`, size: 1, name: `${i}`, length: 1 })),
})

test('names are read', () => {
  expect(read('Porter Robinson - 2014 - Worlds (Deluxe Edition) [FLAC 24-96]')).toEqual({ parts: ['Porter Robinson', 'Worlds'], year: '2014' })
  expect(read('2017 - Shelter Complete Edition').parts).toEqual(['Shelter'])
  expect(read('1989').parts).toEqual([])
})

test('copies of one album become one entry', () => {
  const found = albums([
    copy('m\\Porter Robinson - Nurture', 16), copy('m\\Worlds (2014)'), copy("m\\Porter Robinson - Worlds (''Audiophile Master'')"), copy('x\\2014 - Worlds', 19),
    copy('x\\2015 - Worlds (Remixed)'), copy('y\\Worlds (Remixed)'), copy('x\\2021 - Nurture', 15), copy('z\\Porter Robinson', 40), copy('z\\Sad Machine', 1),
  ], 'porter robinson')
  expect(found.filter((a) => !a.loose).map((a) => [a.title, a.copies.length])).toEqual([['Nurture', 2], ['Worlds', 3], ['Worlds (Remixed)', 2]])
  expect(found.filter((a) => a.loose).map((a) => a.title)).toEqual(['Porter Robinson', 'Sad Machine'])
  expect(found[1]!.year).toBe('2014')
})

test('a copy with songs missing is not the first choice', () => {
  expect(albums([copy('a\\Far', 5), copy('b\\Far'), copy('c\\Far')], 'nova')[0]!.copies.map((c) => c.files.length)).toEqual([12, 12, 5])
})

test('the same title by different artists stays apart when only the title was searched', () => {
  expect(albums([copy('Nova\\Worlds'), copy('Echo\\Worlds'), copy('Echo - Worlds')], 'worlds').map((a) => a.copies.length)).toEqual([1, 2])
})

test('an album called like a year keeps its name', () => {
  expect(albums([copy('Taylor Swift\\1989')], 'taylor swift')[0]!.title).toBe('1989')
})
