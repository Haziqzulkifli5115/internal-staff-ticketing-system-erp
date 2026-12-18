function gearPath(cx: number, cy: number, teeth: number, outer: number, root: number) {
  const step = (Math.PI * 2) / teeth;
  const pts: string[] = [];
  for (let i = 0; i < teeth; i++) {
    const a = i * step;
    const at = (angle: number, r: number) => `${(cx + r * Math.cos(angle)).toFixed(1)} ${(cy + r * Math.sin(angle)).toFixed(1)}`;
    pts.push(at(a - step * 0.32, root), at(a - step * 0.17, outer), at(a + step * 0.17, outer), at(a + step * 0.32, root));
  }
  return `M${pts.join(" L")} Z`;
}

const around = (n: number, r: number, cx: number, cy: number, offset = 0) =>
  Array.from({ length: n }, (_, i) => {
    const a = offset + (i * Math.PI * 2) / n;
    return [cx + r * Math.cos(a), cy + r * Math.sin(a)] as const;
  });

const BIG_GEAR = gearPath(0, 0, 14, 62, 50);
const SMALL_GEAR = gearPath(0, 0, 9, 36, 27);
const DRILLED = [...around(12, 86, 0, 0), ...around(12, 70, 0, 0, Math.PI / 12)];
const SLOTS = around(6, 104, 0, 0, Math.PI / 6);
const LUGS = around(5, 26, 0, 0, -Math.PI / 2);

export default function PartsScene({ className }: { className?: string }) {
  return (
    <div className={`parts-scene ${className ?? ""}`} aria-hidden="true">
      <span className="ps-glow" />
      <svg viewBox="0 0 440 360">
        <defs>
          <linearGradient id="ps-metal" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#f4f4f5" />
            <stop offset=".28" stopColor="#a1a1aa" />
            <stop offset=".62" stopColor="#52525b" />
            <stop offset="1" stopColor="#1f1f23" />
          </linearGradient>
          <linearGradient id="ps-hot" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#fff3b0" />
            <stop offset=".45" stopColor="#facc15" />
            <stop offset="1" stopColor="#854d0e" />
          </linearGradient>
          <radialGradient id="ps-hub" cx=".35" cy=".3" r=".9">
            <stop offset="0" stopColor="#d4d4d8" />
            <stop offset=".55" stopColor="#3f3f46" />
            <stop offset="1" stopColor="#18181b" />
          </radialGradient>
          <linearGradient id="ps-sheen" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#fff" stopOpacity=".55" />
            <stop offset=".5" stopColor="#fff" stopOpacity="0" />
          </linearGradient>
        </defs>

        <g transform="translate(255 150)">
          <g className="ps-spin-slow">
            <circle r="120" fill="url(#ps-metal)" />
            <circle r="120" fill="url(#ps-sheen)" opacity=".5" />
            <circle r="112" fill="none" stroke="#18181b" strokeOpacity=".35" strokeWidth="1.5" />
            {SLOTS.map(([x, y], i) => (
              <path key={i} d={`M${x.toFixed(1)} ${y.toFixed(1)} a 104 104 0 0 1 ${(-y * 0.34).toFixed(1)} ${(x * 0.34).toFixed(1)}`}
                    stroke="#18181b" strokeOpacity=".45" strokeWidth="3" strokeLinecap="round" fill="none" />
            ))}
            {DRILLED.map(([x, y], i) => <circle key={i} cx={x} cy={y} r="4.2" fill="#0e0e10" opacity=".85" />)}
            <circle r="52" fill="url(#ps-hub)" stroke="#e4e4e7" strokeOpacity=".35" />
            {LUGS.map(([x, y], i) => <circle key={i} cx={x} cy={y} r="5.5" fill="#0e0e10" stroke="#d4d4d8" strokeOpacity=".5" />)}
            <circle r="13" fill="#0e0e10" stroke="#e4e4e7" strokeOpacity=".6" strokeWidth="1.5" />
          </g>
        </g>

        <g transform="translate(92 268)">
          <g className="ps-spin">
            <path d={BIG_GEAR} fill="url(#ps-hot)" />
            <circle r="34" fill="#111113" opacity=".55" />
            <circle r="20" fill="url(#ps-hub)" stroke="#fef08a" strokeOpacity=".5" />
            <circle r="7" fill="#0e0e10" />
          </g>
        </g>
        <g transform="translate(170 318)">
          <g className="ps-spin-back">
            <path d={SMALL_GEAR} fill="url(#ps-metal)" />
            <circle r="11" fill="#0e0e10" stroke="#d4d4d8" strokeOpacity=".5" />
          </g>
        </g>

        <g className="ps-float" transform="translate(392 300)">
          <polygon points="0,-24 20.8,-12 20.8,12 0,24 -20.8,12 -20.8,-12" fill="url(#ps-metal)" />
          <polygon points="0,-24 20.8,-12 0,0 -20.8,-12" fill="#fff" opacity=".22" />
          <circle r="9.5" fill="#0e0e10" stroke="#e4e4e7" strokeOpacity=".5" />
        </g>
      </svg>
    </div>
  );
}
