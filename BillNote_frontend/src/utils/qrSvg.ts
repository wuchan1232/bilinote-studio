// Model 2, byte mode, ECC M. Each row: data codewords, ECC per block, blocks, alignment centres.
const versions: [number, number, number, number[]][] = [
  [16, 10, 1, []], [28, 16, 1, [6, 18]], [44, 26, 1, [6, 22]],
  [64, 18, 2, [6, 26]], [86, 24, 2, [6, 30]], [108, 16, 4, [6, 34]],
  [124, 18, 4, [6, 22, 38]], [154, 22, 4, [6, 24, 42]],
  [182, 22, 5, [6, 26, 46]], [216, 26, 5, [6, 28, 50]],
]

function mul(a: number, b: number) {
  let product = 0
  for (; b; b >>>= 1) {
    if (b & 1) product ^= a
    a = (a << 1) ^ (a & 128 ? 0x11d : 0)
  }
  return product
}

function parity(bytes: number[], degree: number) {
  let poly = [1]
  let root = 1
  for (let i = 0; i < degree; i++) {
    poly = [...poly, 0].map((v, j) => v ^ mul(poly[j - 1] || 0, root))
    root = mul(root, 2)
  }
  const buf = bytes.concat(Array<number>(degree).fill(0))
  for (let i = 0; i < bytes.length; i++) {
    const lead = buf[i]
    for (let j = 0; j <= degree; j++) buf[i + j] ^= mul(poly[j], lead)
  }
  return buf.slice(bytes.length)
}

function wordStream(bytes: Uint8Array, version: number) {
  const [total, degree, count] = versions[version - 1]
  const bits: number[] = []
  const append = (v: number, width: number) => {
    for (let i = width - 1; i >= 0; i--) bits.push((v >>> i) & 1)
  }
  append(4, 4)
  append(bytes.length, version === 10 ? 16 : 8)
  bytes.forEach(b => append(b, 8))
  append(0, Math.min(4, total * 8 - bits.length))
  while (bits.length % 8) bits.push(0)
  for (let pad = 0; bits.length < total * 8; pad++) append(pad % 2 ? 0x11 : 0xec, 8)
  const words = Array.from({ length: total }, (_, i) =>
    bits.slice(i * 8, i * 8 + 8).reduce((n, b) => n * 2 + b, 0))
  const blocks = Array.from({ length: count }, (_, i) =>
    words.splice(0, Math.floor(total / count) + Number(i >= count - total % count)))
  bits.length = 0
  for (const group of [blocks, blocks.map(block => parity(block, degree))]) {
    for (let j = 0; j < group[count - 1].length; j++) {
      for (const block of group) if (j < block.length) append(block[j], 8)
    }
  }
  return bits
}

function bch(data: number, shift: number, divisor: number) {
  let v = data << shift
  while (v >= 1 << shift) v ^= divisor << (31 - Math.clz32(v) - shift)
  return (data << shift) | v
}

function cost(grid: boolean[][]) {
  const n = grid.length
  let score = 0
  let dark = 0
  for (let i = 0; i < n; i++) {
    for (const line of [grid[i], grid.map(row => row[i])]) {
      let run = 0
      let windowBits = 0
      line.forEach((cell, j) => {
        run = cell === line[j - 1] ? run + 1 : 1
        if (run >= 5) score += run === 5 ? 3 : 1
        windowBits = (windowBits * 2 + Number(cell)) & 2047
        if (j >= 10 && (windowBits === 0x05d || windowBits === 0x5d0)) score += 40
      })
    }
    grid[i].forEach((cell, j) => {
      dark += Number(cell)
      if (i && j && cell === grid[i - 1][j] && cell === grid[i][j - 1] && cell === grid[i - 1][j - 1]) score += 3
    })
  }
  return score + Math.floor(Math.abs(dark * 20 - n * n * 10) / (n * n)) * 10
}

export function encodeQrMatrix(text: string): boolean[][] {
  const bytes = new TextEncoder().encode(text)
  const version = versions.findIndex(([cap], i) => bytes.length <= cap - (i === 9 ? 3 : 2)) + 1
  if (!version) throw new RangeError('配对内容超过二维码容量')
  const bits = wordStream(bytes, version)
  const n = 17 + 4 * version
  const centres = versions[version - 1][3]
  const draw = (mask: number) => {
    const base = Array.from({ length: n }, () => Array<boolean | null>(n).fill(null))
    const set = (x: number, y: number, v: boolean) => {
      if (x >= 0 && x < n && y >= 0 && y < n) base[y][x] = v
    }
    for (const [x, y] of [[3, 3], [n - 4, 3], [3, n - 4]]) {
      for (let i = -4; i <= 4; i++) for (let j = -4; j <= 4; j++) {
        const d = Math.max(Math.abs(i), Math.abs(j))
        set(x + i, y + j, d < 2 || d === 3)
      }
    }
    for (const x of centres) for (const y of centres) {
      if (base[y][x] !== null) continue
      for (let i = -2; i <= 2; i++) for (let j = -2; j <= 2; j++) {
        set(x + i, y + j, Math.max(Math.abs(i), Math.abs(j)) !== 1)
      }
    }
    for (let i = 8; i < n - 8; i++) {
      if (base[6][i] === null) set(i, 6, !(i % 2))
      if (base[i][6] === null) set(6, i, !(i % 2))
    }
    if (version >= 7) {
      const v = bch(version, 12, 0x1f25)
      for (let i = 0; i < 18; i++) {
        const a = n - 11 + i % 3
        const b = Math.floor(i / 3)
        const bit = Boolean((v >> i) & 1)
        set(a, b, bit)
        set(b, a, bit)
      }
    }
    const format = bch(mask, 10, 0x537) ^ 0x5412
    for (let i = 0; i < 15; i++) {
      const bit = Boolean((format >> i) & 1)
      set(8, i < 6 ? i : i < 8 ? i + 1 : n - 15 + i, bit)
      set(i < 8 ? n - 1 - i : i === 8 ? 7 : 14 - i, 8, bit)
    }
    set(8, n - 8, true)
    let cursor = 0
    let up = true
    for (let right = n - 1; right > 0; right -= 2) {
      if (right === 6) right--
      for (let i = 0; i < n; i++) for (const x of [right, right - 1]) {
        const y = up ? n - 1 - i : i
        if (base[y][x] !== null) continue
        const p = x * y
        const masked = [(x + y) % 2, y % 2, x % 3, (x + y) % 3,
          (Math.floor(y / 2) + Math.floor(x / 3)) % 2, p % 2 + p % 3,
          (p % 2 + p % 3) % 2, ((x + y) % 2 + p % 3) % 2][mask] === 0
        set(x, y, Boolean(bits[cursor++]) !== masked)
      }
      up = !up
    }
    return base.map(row => row.map(Boolean))
  }
  return Array.from({ length: 8 }, (_, mask) => draw(mask))
    .map(grid => ({ grid, score: cost(grid) })).sort((a, b) => a.score - b.score)[0].grid
}

export function renderQrSvg(text: string, options: { size?: number; margin?: number; fg?: string; bg?: string } = {}) {
  const matrix = encodeQrMatrix(text)
  const margin = Number.isInteger(options.margin) ? Math.min(32, Math.max(0, options.margin ?? 4)) : 4
  const size = Number.isFinite(options.size) ? Math.round(Math.min(2048, Math.max(64, options.size ?? 224))) : 224
  const color = (value: string | undefined, fallback: string) =>
    value && /^#(?:[a-fA-F0-9]{3}|[a-fA-F0-9]{6})$/.test(value) ? value : fallback
  const n = matrix.length + 2 * margin
  const d = matrix.map((row, y) => row.map((dark, x) => dark ? `M${x + margin} ${y + margin}h1v1h-1z` : '').join('')).join('')
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}" viewBox="0 0 ${n} ${n}" shape-rendering="crispEdges"><rect width="${n}" height="${n}" fill="${color(options.bg, '#fff')}"/><path fill="${color(options.fg, '#000')}" d="${d}"/></svg>`
}
