export function time(seconds: number): string {
  const all = Math.max(0, Math.floor(seconds))
  const [h, m, s] = [Math.floor(all / 3600), Math.floor(all / 60) % 60, all % 60]
  return (h ? `${h}:${String(m).padStart(2, '0')}` : String(m)) + `:${String(s).padStart(2, '0')}`
}

export function long(seconds: number): string {
  const minutes = Math.round(seconds / 60)
  return minutes < 60 ? `${minutes} min` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`
}

export function size(bytes: number): string {
  return bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(bytes / 1e6))} MB`
}

export const count = (n: number, one: string, many = one + 's') => `${n.toLocaleString('en')} ${n === 1 ? one : many}`

export function quality(song: { codec: string; bit_depth: number | null; sample_rate: number | null; bitrate: number | null; lossless: number }): string {
  const name = song.codec.toUpperCase()
  if (song.lossless && song.bit_depth && song.sample_rate) return `${name} ${song.bit_depth}/${song.sample_rate / 1000}`
  return song.bitrate ? `${name} ${Math.round(song.bitrate / 1000)}` : name
}

/** The line being sung. -1 before the first one. */
export function lineAt(lines: { at: number | null }[], position: number): number {
  let [low, high] = [0, lines.length]
  while (low < high) {
    const middle = (low + high) >> 1
    if ((lines[middle]!.at ?? 0) <= position) low = middle + 1
    else high = middle
  }
  return low - 1
}

/** What a list sorted this way is divided by, or null if headings make no sense. */
export function heading(sort: string, item: { title: string; artist: string; year: number | null }): string | null {
  if (sort === 'year') return item.year ? `${Math.floor(item.year / 10) * 10}s` : 'No year'
  if (sort !== 'title' && sort !== 'artist') return null
  const text = (sort === 'title' ? item.title : item.artist).normalize('NFKD').toUpperCase()
  const first = text.replace(/^(THE|AN|A) (?=\S)/, '').match(/[\p{L}\p{N}]/u)?.[0]
  return first && /\p{L}/u.test(first) ? first : '#'
}
