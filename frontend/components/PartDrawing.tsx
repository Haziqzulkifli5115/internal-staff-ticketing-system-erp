type Props = { className?: string; caption?: boolean };

const OUTLINE =
  "M60 214 L60 124 Q60 94 90 94 L168 94 L198 64 L322 64 L352 94 L430 94 Q460 94 460 124 " +
  "L460 214 Q460 244 430 244 L352 244 L322 274 L198 274 L168 244 L90 244 Q60 244 60 214 Z";

export default function PartDrawing({ className, caption = true }: Props) {
  return (
    <figure className={`part-drawing ${className ?? ""}`}>
      <svg viewBox="0 0 520 330" role="img" aria-labelledby="pd-title">
        <title id="pd-title">Front view of brake caliper bracket FG-BR-220</title>
        <g className="pd-centre">
          <line x1="36" y1="169" x2="484" y2="169" />
          <line x1="260" y1="52" x2="260" y2="284" />
          <line x1="110" y1="134" x2="110" y2="204" />
          <line x1="410" y1="134" x2="410" y2="204" />
        </g>
        <path className="pd-line pd-l1" pathLength={1} d={OUTLINE} />
        <rect className="pd-line pd-l2" pathLength={1} x="204" y="124" width="112" height="90" rx="16" />
        <circle className="pd-line pd-l3" pathLength={1} cx="110" cy="169" r="19" />
        <circle className="pd-line pd-l3" pathLength={1} cx="410" cy="169" r="19" />
        <circle className="pd-line pd-l4" pathLength={1} cx="260" cy="84" r="7" />
        <circle className="pd-line pd-l4" pathLength={1} cx="260" cy="254" r="7" />
        <g className="pd-dim">
          <path d="M110 140 V36 M410 140 V36" className="pd-ext" />
          <path d="M116 44 H404" className="pd-measure" />
          <path d="M116 40 L110 44 L116 48 Z M404 40 L410 44 L404 48 Z" className="pd-arrow" />
          <text x="260" y="38" textAnchor="middle">150</text>
          <path d="M60 248 V312 M460 248 V312" className="pd-ext" />
          <path d="M66 304 H454" className="pd-measure" />
          <path d="M66 300 L60 304 L66 308 Z M454 300 L460 304 L454 308 Z" className="pd-arrow" />
          <text x="260" y="298" textAnchor="middle">180</text>
          <path d="M96 155 L46 82 H8" className="pd-measure" />
          <text x="8" y="75">⌀ 12 H7</text>
        </g>
      </svg>
      {caption && (
        <figcaption>
          <span>Brake caliper bracket</span>
          <span className="code">FG-BR-220</span>
        </figcaption>
      )}
    </figure>
  );
}
