import { useEffect, useRef } from 'react'

// A seal pulls with its front flipper. The head leads, the back arches,
// then the hind flippers slide in. The laptop and the ground stay put.
const poses = [
  // time, head x, head y, back lift, hips x, tail lift, paw x
  [0, 16, 0, 0, 1, 0, 12],
  [0.5, 11, -4, 1, 1, 4, 2],
  [1.04, 0, 3, 7, -2, 11, 0],
  [1.55, 0, 0, 2, -15, -3, 0],
  [1.94, -3, -4, 0, -15, 0, -5],
  [2.42, -12, 3, 7, -16, 8, -5],
  [2.95, -11, 1, 1, -27, -2, -4],
  [3.5, -10, 0, 0, -26, 0, 0],
  [6.3, -10, 0, 0, -26, 0, 0],
  [6.95, -5, -5, 6, -12, 12, 4],
  [7.56, 8, -2, 1, -9, -4, 9],
  [8.12, 11, -5, 5, 0, 8, 10],
  [8.87, 16, 0, 0, 1, 0, 12],
  [10.4, 16, 0, 0, 1, 0, 12],
]
const cycle = poses[poses.length - 1][0]
function pose(t: number) {
  const i = poses.findIndex((p) => p[0] > t)
  const a = poses[i - 1],
    b = poses[i]
  const w = (1 - Math.cos((Math.PI * (t - a[0])) / (b[0] - a[0]))) / 2
  return a.map((v, j) => v + (b[j] - v) * w)
}
function outline(x: number, y: number, arch: number, hip: number, lift: number) {
  const h = 352 + hip
  const m = 227 + (x + hip) / 2
  return `M${150 + x} ${38 + y}
    C${172 + x} ${51 + y} ${172 + x} ${62 - arch} ${m} ${69 - arch}
    S${h - 34} 111 ${h - 6} 103
    C${h + 18} 100 ${h} ${68 - lift} ${h + 31} ${53 - lift}
    Q${h + 48} ${47 - lift} ${h + 39} ${79 - lift}
    Q${h + 62} ${55 - lift} ${h + 70} ${65 - lift}
    Q${h + 78} ${83 - lift} ${h + 42} 105
    Q${h + 27} 112 ${h + 10} 126
    Q${h - 10} 144 ${h - 53} 144 L${154 + x} 144
    Q${120 + x} 143 ${105 + x} ${107 + y}
    Q${99 + x} ${91 + y} ${88 + x} ${88 + y}
    Q${69 + x} ${90 + y} ${64 + x} ${77 + y}
    C${59 + x} ${65 + y} ${72 + x} ${66 + y} ${73 + x} ${60 + y}
    Q${76 + x} ${41 + y} ${96 + x} ${30 + y}
    Q${127 + x} ${14 + y} ${150 + x} ${38 + y}Z`
}
function flipper(x: number, y: number, paw: number, tap: number) {
  return `M${146 + x} ${104 + y} C${127 + x} 137 ${100 + paw} ${90 - tap} ${77 + paw} ${129 - tap}
    Q${71 + paw} ${138 - tap} ${84 + paw} ${137 - tap}
    L${105 + paw} ${136 - tap} C${120 + x} 136 ${135 + x} 158 ${168 + x} 135
    M${84 + paw} ${136 - tap} l4 -6 M${92 + paw} ${136 - tap} l4 -5`
}

export default function DeskSeal() {
  const ref = useRef<SVGSVGElement>(null)
  useEffect(() => {
    const node = ref.current!
    const part = (name: string) => node.querySelector<SVGElement>('[data-part="' + name + '"]')!
    const head = part('head'),
      body = part('body'),
      tail = part('tail'),
      fin = part('fin'),
      eye = part('eye'),
      spots = part('spots'),
      spark = part('spark')
    const media = window.matchMedia('(prefers-reduced-motion: reduce)')
    let frame = 0,
      visible = false,
      last = 0
    function draw(now: number) {
      if (now - last >= 1000 / 36 || !last) {
        last = now
        const t = (now / 1000) % cycle
        const [, x, dy, arch, hip, lift, paw] = pose(t)
        const y = dy + 1.4 * Math.sin((2 * Math.PI * t) / 2.6)
        const tap = t > 3.5 && t < 6.3 ? 4 * Math.pow(Math.sin(((t - 3.5) * Math.PI) / 0.56), 6) : 0
        head.setAttribute('transform', `translate(${x} ${y})`)
        tail.setAttribute('transform', `translate(${hip} ${-lift})`)
        body.setAttribute('d', outline(x, y, arch, hip, lift))
        spots.setAttribute('transform', `translate(${(x + hip) / 2} ${-arch * 0.92})`)
        fin.setAttribute('d', flipper(x, y, paw, tap))
        eye.setAttribute(
          'ry',
          String(Math.min(3.6, Math.abs(t - 3.18) * 38 + 0.18, Math.abs(t - 8.6) * 38 + 0.18)),
        )
        spark.setAttribute('opacity', String(0.75 + tap * 0.0625))
      }
      frame = requestAnimationFrame(draw)
    }
    function sync() {
      cancelAnimationFrame(frame)
      if (!media.matches && visible && !document.hidden) {
        last = 0
        frame = requestAnimationFrame(draw)
      }
    }
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting
      sync()
    })
    observer.observe(node)
    document.addEventListener('visibilitychange', sync)
    media.addEventListener('change', sync)
    return () => {
      observer.disconnect()
      cancelAnimationFrame(frame)
      document.removeEventListener('visibilitychange', sync)
      media.removeEventListener('change', sync)
    }
  }, [])
  return (
    <div className="art" aria-hidden>
      <svg
        ref={ref}
        viewBox="0 0 430 164"
        width="100%"
        height="100%"
        fill="#fff"
        stroke="#17171c"
        strokeWidth="2.65"
        strokeLinejoin="round"
        strokeLinecap="round"
      >
        <ellipse cx="196" cy="147" rx="163" ry="2" fill="#c5cbea" stroke="none" />
        <path data-part="body" d={outline(0, 0, 0, 0, 0)} />
        <g data-part="tail">
          <path d="M377 92 Q384 81 391 79 M386 92 l11 -10" strokeWidth="2" fill="none" />
        </g>
        <g data-part="head">
          <path fill="#17171c" d="M64 71 q12 -2 5 5 Q65 80 64 71 M70 77 q1 9 8 9" strokeWidth="2" />
          <path d="M88 60 l14 -2" strokeWidth="2.2" />
          <ellipse data-part="eye" fill="#17171c" stroke="none" cx="95" cy="62" rx="4" ry="3.6" />
          <path
            d="M85 73 q15 -3 29 4 M86 77 q15 0 28 8 M85 80 q12 3 22 11 M66 79 l-8 9 M68 81 l-6 10"
            fill="none"
            strokeWidth="1.35"
          />
          <path d="M81 75h.1 M78 78h.1 M83 79h.1" strokeWidth="1.9" />
        </g>
        <g data-part="spots" fill="#17171c" stroke="none">
          <ellipse cx="184" cy="73" rx="8.8" ry="4.2" transform="rotate(20 184 73)" />
          <ellipse cx="226" cy="82" rx="14.2" ry="5.1" transform="rotate(16 226 82)" />
          <ellipse cx="202" cy="90" rx="7.2" ry="3.5" transform="rotate(20 202 90)" />
          <ellipse cx="276" cy="99" rx="10" ry="4.5" transform="rotate(25 276 99)" />
          <ellipse cx="252" cy="103" rx="5.7" ry="3.2" transform="rotate(18 252 103)" />
        </g>
        <path fill="#5961e8" d="M51 136 H115 Q124 140 116 145 H51Z" />
        <path data-part="fin" d={flipper(0, 0, 0, 0)} />
        <path
          fill="#5862e3"
          d="M13 90 Q5 90 8 98 L27 140 Q29 145 36 145 L68 145 Q76 145 72 137 L53 95 Q51 90 45 90Z"
        />
        <g data-part="spark">
          <path
            d="M37 105 Q40 113 48 115 Q41 117 42 124 Q39 117 31 115 Q38 113 37 105"
            stroke="none"
          />
          <path d="M39 79 l-8 -7 M45 75 l-3 -10" />
        </g>
      </svg>
    </div>
  )
}
