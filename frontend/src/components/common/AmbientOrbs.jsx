// src/components/common/AmbientOrbs.jsx
// Decorative ambient background orbs — pointer-events-none, position:fixed.
// variant prop selects a preset orb configuration.

const PRESETS = {
  dashboard: [
    { top: '-15%', left: '-8%',  w: 550, h: 550, color: 'rgba(6,182,212,0.04)',   blur: 60 },
    { bottom: '-8%', right: '5%', w: 400, h: 400, color: 'rgba(139,92,246,0.04)', blur: 50 },
  ],
  library: [
    { top: '-10%', right: '-5%', w: 500, h: 500, color: 'rgba(16,185,129,0.03)',  blur: 60 },
    { bottom: '5%', left: '-5%', w: 350, h: 350, color: 'rgba(6,182,212,0.04)',   blur: 50 },
  ],
  default: [
    { top: '-20%', left: '-10%', w: 600, h: 600, color: 'rgba(6,182,212,0.03)',   blur: 60 },
    { bottom: '-10%', right: '10%', w: 400, h: 400, color: 'rgba(139,92,246,0.04)', blur: 50 },
  ],
}

export default function AmbientOrbs({ variant = 'default' }) {
  const orbs = PRESETS[variant] || PRESETS.default
  return (
    <div className="pointer-events-none fixed inset-0 z-0 overflow-hidden">
      {orbs.map((orb, i) => (
        <div
          key={i}
          className="absolute rounded-full"
          style={{
            top: orb.top, bottom: orb.bottom,
            left: orb.left, right: orb.right,
            width: orb.w, height: orb.h,
            background: `radial-gradient(circle, ${orb.color} 0%, transparent 70%)`,
            filter: `blur(${orb.blur}px)`,
          }}
        />
      ))}
    </div>
  )
}
