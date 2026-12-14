import React, { useEffect, useRef, useState } from "react";

interface EvBootLoaderProps {
  ready: boolean;
  onComplete: () => void;
}

const CYCLE_MS = 3300;
const TOTAL_SEGMENTS = 8;

function clamp01(v: number): number {
  return Math.max(0, Math.min(1, v));
}

function easeOutCubic(x: number): number {
  const t = clamp01(x);
  return 1 - Math.pow(1 - t, 3);
}

function easeInCubic(x: number): number {
  const t = clamp01(x);
  return t * t * t;
}

/** Return bar accent color based on active charge ratio [0..1] */
function chargeColor(soc: number): { fill: string; glow: string } {
  if (soc < 0.3) {
    return {
      fill: "#FB7185",
      glow: "rgba(251, 113, 133, 0.55)",
    };
  }
  if (soc < 0.62) {
    return {
      fill: "#FBBF24",
      glow: "rgba(251, 191, 36, 0.50)",
    };
  }
  return {
    fill: "#2DD4BF",
    glow: "rgba(45, 212, 191, 0.65)",
  };
}

/** Sample cubic Bezier point for energy pulse orbs traveling along charging cable */
function cubicBezierPoint(
  t: number,
  p0: [number, number],
  p1: [number, number],
  p2: [number, number],
  p3: [number, number],
): [number, number] {
  const u = 1 - t;
  const tt = t * t;
  const uu = u * u;
  const uuu = uu * u;
  const ttt = tt * t;
  return [
    uuu * p0[0] + 3 * uu * t * p1[0] + 3 * u * tt * p2[0] + ttt * p3[0],
    uuu * p0[1] + 3 * uu * t * p1[1] + 3 * u * tt * p2[1] + ttt * p3[1],
  ];
}

export const EvBootLoader: React.FC<EvBootLoaderProps> = ({ ready, onComplete }) => {
  const [phaseProgress, setPhaseProgress] = useState<number>(0);
  const [exiting, setExiting] = useState<boolean>(false);
  const readyRef = useRef(ready);
  readyRef.current = ready;

  const doneRef = useRef(false);
  const startTimeRef = useRef<number | null>(null);

  const triggerExit = () => {
    if (doneRef.current) return;
    doneRef.current = true;
    setExiting(true);
    window.setTimeout(() => {
      onComplete();
    }, 420);
  };

  useEffect(() => {
    const prefersReduced =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

    if (prefersReduced) {
      setPhaseProgress(0.85);
      const t = window.setTimeout(() => triggerExit(), ready ? 450 : 1200);
      return () => window.clearTimeout(t);
    }

    let rafId = 0;

    const tick = (now: number) => {
      if (doneRef.current) return;
      if (startTimeRef.current === null) {
        startTimeRef.current = now;
      }
      const elapsed = now - startTimeRef.current;

      // Once at least one full story cycle completes AND data is ready (or >6.5s fallback), fade out smoothly.
      if (elapsed >= CYCLE_MS && (readyRef.current || elapsed >= 6500)) {
        setPhaseProgress(1);
        triggerExit();
        return;
      }

      const loopP = (elapsed % CYCLE_MS) / CYCLE_MS;
      setPhaseProgress(loopP);
      rafId = window.requestAnimationFrame(tick);
    };

    rafId = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(rafId);
  }, []);

  // 0.00 - 0.26: EV cruises in from left on low charge and brakes to stop beside charger pylon
  // 0.26 - 0.72: Plug connects; cable pulses energy; segmented battery charges bottom-to-top
  // 0.72 - 1.00: Cable detaches; EV headlights flare; car rockets away to the right
  const p = phaseProgress;
  const isDrivingIn = p < 0.26;
  const isCharging = p >= 0.26 && p < 0.72;
  const isLaunching = p >= 0.72;

  let carX = 228;
  let carSpeed = 0;
  if (isDrivingIn) {
    const u = easeOutCubic(p / 0.26);
    carX = 26 + (228 - 26) * u;
    carSpeed = (1 - u) * 1.15;
  } else if (isLaunching) {
    const u = easeInCubic((p - 0.72) / 0.28);
    carX = 228 + (660 - 228) * u;
    carSpeed = 0.4 + u * 2.6;
  }

  let soc = 0.14;
  if (isDrivingIn) {
    soc = 0.18 - 0.04 * (p / 0.26);
  } else if (isCharging) {
    const chargeU = clamp01((p - 0.26) / (0.72 - 0.26));
    soc = 0.14 + 0.86 * chargeU;
  } else {
    soc = 1.0;
  }

  const litSegments = Math.max(1, Math.min(TOTAL_SEGMENTS, Math.round(soc * TOTAL_SEGMENTS)));
  const palette = chargeColor(soc);
  const bounceY = carSpeed > 0.05 ? Math.sin(p * Math.PI * 26) * 1.1 : 0;

  const wheelSpinDeg = isDrivingIn
    ? easeOutCubic(p / 0.26) * 520
    : isLaunching
      ? 520 + easeInCubic((p - 0.72) / 0.28) * 1080
      : 520;

  const roadOffset = isDrivingIn
    ? -(easeOutCubic(p / 0.26) * 160)
    : isLaunching
      ? -160 - easeInCubic((p - 0.72) / 0.28) * 320
      : -160;

  let cableExtend = 0;
  if (isCharging) {
    const cu = (p - 0.26) / (0.72 - 0.26);
    if (cu < 0.14) cableExtend = easeOutCubic(cu / 0.14);
    else if (cu > 0.9) cableExtend = 1 - easeInCubic((cu - 0.9) / 0.1);
    else cableExtend = 1;
  }

  const cableStart: [number, number] = [402, 108];
  const cableC1: [number, number] = [386, 154];
  const cableC2: [number, number] = [355, 152];
  const cableEnd: [number, number] = [
    402 + (332 - 402) * cableExtend,
    108 + (127 - 108) * cableExtend,
  ];
  const cablePath = `M ${cableStart[0]} ${cableStart[1]} C ${cableC1[0]} ${cableC1[1]}, ${cableC2[0]} ${cableC2[1]}, ${cableEnd[0]} ${cableEnd[1]}`;

  const brakeGlowOpacity = isDrivingIn && p > 0.14 ? 0.95 : isCharging ? 0.45 : 0;
  const headlightBoost = isLaunching ? 1 : isDrivingIn ? 0.55 : 0.25;

  return (
    <div
      role="status"
      aria-label="Loading EV Infrastructure Control Room"
      className={`fixed inset-0 z-50 flex flex-col items-center justify-center bg-[#16141A] px-4 transition-opacity duration-500 ${
        exiting ? "opacity-0 pointer-events-none" : "opacity-100"
      }`}
    >
      {/* Ambient radial energy field */}
      <div
        className="pointer-events-none absolute inset-0"
        style={{
          background: isCharging
            ? "radial-gradient(circle at 50% 45%, rgba(45, 212, 191, 0.16), rgba(56, 189, 248, 0.05) 40%, transparent 70%)"
            : isLaunching
              ? "radial-gradient(circle at 55% 45%, rgba(52, 211, 153, 0.18), rgba(45, 212, 191, 0.06) 42%, transparent 72%)"
              : "radial-gradient(circle at 48% 45%, rgba(251, 113, 133, 0.11), rgba(251, 191, 36, 0.05) 40%, transparent 70%)",
          transition: "background 280ms ease",
        }}
      />

      {/* Subtle blueprint dot grid */}
      <div
        className="pointer-events-none absolute inset-0 opacity-20"
        style={{
          backgroundImage:
            "radial-gradient(rgba(255, 248, 240, 0.18) 1px, transparent 1px)",
          backgroundSize: "26px 26px",
        }}
      />

      {/* Pure Visual Stage: Zero text, zero buttons, full focus on Charger + EV animation */}
      <div className="relative z-10 w-full max-w-3xl flex flex-col items-center gap-7">
        {/* Centered Segmented Battery Charger */}
        <svg
          width="90"
          height="146"
          viewBox="0 0 76 124"
          className="relative"
          style={{
            filter: `drop-shadow(0 0 ${isLaunching ? 26 : isCharging ? 20 : 12}px ${palette.glow})`,
          }}
          aria-hidden="true"
        >
          {/* Terminal cap */}
          <rect
            x="26"
            y="4"
            width="24"
            height="9"
            rx="3.5"
            fill="#272432"
            stroke="rgba(255,248,240,0.34)"
            strokeWidth="1.5"
          />
          {/* Outer battery shell */}
          <rect
            x="8"
            y="13"
            width="60"
            height="104"
            rx="13"
            fill="#1B1823"
            stroke={isCharging || isLaunching ? palette.fill : "rgba(255,248,240,0.34)"}
            strokeWidth="2.5"
          />
          {/* Inner recessed bay */}
          <rect x="14" y="19" width="48" height="92" rx="8" fill="#100E15" />

          {/* 8 Segmented Energy Bars (bottom to top) */}
          {Array.from({ length: TOTAL_SEGMENTS }).map((_, i) => {
            const isLit = i < litSegments;
            const y = 100 - i * 10.6;
            const isTopActiveBar = isLit && i === litSegments - 1 && isCharging;
            return (
              <rect
                key={i}
                x="18"
                y={y}
                width="40"
                height="7.6"
                rx="2.6"
                fill={isLit ? palette.fill : "rgba(255,255,255,0.06)"}
                opacity={isTopActiveBar ? 0.85 + Math.sin(p * 70) * 0.15 : isLit ? 0.96 : 0.45}
              />
            );
          })}

          {/* Crisp lightning core during active charge */}
          {isCharging && (
            <path
              d="M42 42 L29 63 H38 L34 81 L48 58 H39 Z"
              fill="#F5F2EB"
              stroke="#100E15"
              strokeWidth="1.4"
              opacity="0.94"
            />
          )}
        </svg>

        {/* Centered EV Driving -> Stopping -> Charging -> Launching Diorama */}
        <div className="w-full rounded-2xl border border-white/10 bg-[#1B1824]/75 p-4 shadow-2xl backdrop-blur-md">
          <svg viewBox="0 0 640 176" className="w-full h-auto overflow-hidden" aria-hidden="true">
            <defs>
              <linearGradient id="headlightCone" x1="0%" y1="50%" x2="100%" y2="50%">
                <stop
                  offset="0%"
                  stopColor={isLaunching ? "#5EEAD4" : "#FDE68A"}
                  stopOpacity="0.55"
                />
                <stop
                  offset="100%"
                  stopColor={isLaunching ? "#2DD4BF" : "#FDE68A"}
                  stopOpacity="0"
                />
              </linearGradient>
              <linearGradient id="evBodyGrad" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stopColor="#2A3142" />
                <stop offset="55%" stopColor="#1D2230" />
                <stop offset="100%" stopColor="#131620" />
              </linearGradient>
              <linearGradient id="pylonBody" x1="0%" y1="0%" x2="0%" y2="100%">
                <stop offset="0%" stopColor="#282536" />
                <stop offset="100%" stopColor="#181622" />
              </linearGradient>
              <filter id="neonGlow" x="-30%" y="-30%" width="160%" height="160%">
                <feGaussianBlur stdDeviation="3.2" result="blur" />
                <feMerge>
                  <feMergeNode in="blur" />
                  <feMergeNode in="SourceGraphic" />
                </feMerge>
              </filter>
            </defs>

            {/* Distant skyline */}
            <g opacity="0.16" fill="#B8B1BE">
              <rect x="40" y="72" width="22" height="72" rx="2" />
              <rect x="68" y="88" width="18" height="56" rx="2" />
              <rect x="130" y="64" width="26" height="80" rx="2" />
              <rect x="164" y="92" width="20" height="52" rx="2" />
              <rect x="485" y="76" width="24" height="68" rx="2" />
              <rect x="515" y="58" width="30" height="86" rx="2" />
              <rect x="554" y="86" width="22" height="58" rx="2" />
            </g>

            {/* Charging pad */}
            <ellipse
              cx="318"
              cy="148"
              rx="105"
              ry="9"
              fill={isCharging ? "rgba(45, 212, 191, 0.22)" : "rgba(255, 248, 240, 0.04)"}
            />

            {/* Highway */}
            <rect x="0" y="144" width="640" height="32" fill="#100E15" />
            <line
              x1="0"
              y1="144"
              x2="640"
              y2="144"
              stroke="rgba(255,248,240,0.16)"
              strokeWidth="1.5"
            />

            {/* Scrolling dashed lane markers */}
            <g transform={`translate(${((roadOffset % 64) + 64) % 64 - 64}, 0)`}>
              {Array.from({ length: 12 }).map((_, i) => (
                <rect
                  key={i}
                  x={i * 64}
                  y="158"
                  width={isLaunching ? 42 : 30}
                  height="3.5"
                  rx="1.75"
                  fill={isLaunching ? "rgba(45, 212, 191, 0.55)" : "rgba(255, 248, 240, 0.24)"}
                />
              ))}
            </g>

            {/* DC Fast Charging Station Pylon */}
            <g transform="translate(396, 48)">
              <rect x="4" y="90" width="44" height="6" rx="2" fill="#322E40" />
              <rect
                x="9"
                y="12"
                width="34"
                height="80"
                rx="7"
                fill="url(#pylonBody)"
                stroke={isCharging || isLaunching ? "#2DD4BF" : "rgba(255,248,240,0.22)"}
                strokeWidth="1.6"
              />
              <path d="M 3 14 L 49 14 L 45 5 L 7 5 Z" fill="#363247" />
              <rect
                x="15"
                y="21"
                width="22"
                height="24"
                rx="4"
                fill="#0D0B12"
                stroke="rgba(255,248,240,0.12)"
              />
              <rect
                x="18"
                y={24 + 18 * (1 - soc)}
                width="16"
                height={Math.max(2, 18 * soc)}
                rx="2"
                fill={palette.fill}
                filter="url(#neonGlow)"
              />
              <rect
                x="38"
                y="18"
                width="2.5"
                height="66"
                rx="1.2"
                fill={isCharging || isLaunching ? "#2DD4BF" : "#FBBF24"}
                opacity={isCharging ? 0.95 : 0.45}
              />
              <circle cx="6" cy="60" r="4" fill="#14121B" stroke="#5EEAD4" strokeWidth="1.5" />
            </g>

            {/* Articulated Charging Cable + Flowing Energy Pulses */}
            {cableExtend > 0.05 && (
              <g>
                <path
                  d={cablePath}
                  fill="none"
                  stroke="#0C0B10"
                  strokeWidth="6"
                  strokeLinecap="round"
                />
                <path
                  d={cablePath}
                  fill="none"
                  stroke="#2DD4BF"
                  strokeWidth="2.8"
                  strokeLinecap="round"
                  filter="url(#neonGlow)"
                />
                {cableExtend > 0.85 &&
                  [0, 0.33, 0.66].map((offset) => {
                    const orbT = (((p - 0.26) * 5.2 + offset) % 1 + 1) % 1;
                    const [ox, oy] = cubicBezierPoint(
                      orbT,
                      cableStart,
                      cableC1,
                      cableC2,
                      cableEnd,
                    );
                    return (
                      <circle
                        key={offset}
                        cx={ox}
                        cy={oy}
                        r="4.2"
                        fill="#ECFEFF"
                        filter="url(#neonGlow)"
                      />
                    );
                  })}
              </g>
            )}

            {/* Aerodynamic EV Car */}
            <g transform={`translate(${carX}, ${92 + bounceY})`}>
              {(isCharging || isLaunching) && (
                <ellipse
                  cx="66"
                  cy="51"
                  rx={isLaunching ? 68 : 54}
                  ry="6"
                  fill={isCharging ? "rgba(45, 212, 191, 0.36)" : "rgba(52, 211, 153, 0.42)"}
                  filter="url(#neonGlow)"
                />
              )}

              {/* Headlight beam cone */}
              <polygon
                points={`126,28 ${126 + (isLaunching ? 145 : 85)},14 ${126 + (isLaunching ? 145 : 85)},44 126,34`}
                fill="url(#headlightCone)"
                opacity={headlightBoost}
              />

              {/* Speed wind lines trailing rear */}
              {carSpeed > 0.25 && (
                <g
                  opacity={Math.min(0.85, carSpeed * 0.45)}
                  stroke={isLaunching ? "#5EEAD4" : "#94A3B8"}
                  strokeLinecap="round"
                >
                  <line x1="-18" y1="18" x2="-52" y2="18" strokeWidth="2.2" />
                  <line x1="-8" y1="29" x2="-66" y2="29" strokeWidth="1.8" />
                  <line x1="-16" y1="39" x2="-44" y2="39" strokeWidth="1.5" />
                </g>
              )}

              {/* EV body */}
              <path
                d="M 8 34 L 12 22 C 18 14, 34 6, 56 6 L 82 6 C 98 6, 112 16, 124 22 L 130 29 C 132 33, 130 41, 124 42 L 12 42 C 6 42, 5 38, 8 34 Z"
                fill="url(#evBodyGrad)"
                stroke={isCharging || isLaunching ? "#2DD4BF" : "rgba(255,248,240,0.28)"}
                strokeWidth="1.6"
              />

              {/* Cabin */}
              <path
                d="M 33 21 C 40 12, 52 9, 64 9 L 80 9 C 92 9, 102 15, 109 21 Z"
                fill="#0F172A"
                stroke="rgba(148, 163, 184, 0.35)"
                strokeWidth="1"
              />
              <line
                x1="48"
                y1="11"
                x2="72"
                y2="11"
                stroke="rgba(255,255,255,0.22)"
                strokeWidth="1.2"
                strokeLinecap="round"
              />

              {/* Integrated door SoC strip */}
              <rect x="44" y="30" width="44" height="4" rx="2" fill="#0B0E14" />
              <rect
                x="44"
                y="30"
                width={Math.max(4, 44 * soc)}
                height="4"
                rx="2"
                fill={palette.fill}
                filter="url(#neonGlow)"
              />

              {/* Charge port */}
              <circle
                cx="106"
                cy="34"
                r="3.2"
                fill={isCharging ? "#5EEAD4" : "#1E293B"}
                stroke={isCharging ? "#ECFEFF" : "rgba(255,255,255,0.25)"}
                strokeWidth="1"
              />

              {/* Headlight & brake light */}
              <path
                d="M 122 25 L 129 28 L 124 31 Z"
                fill={isLaunching ? "#ECFEFF" : "#FEF08A"}
                filter="url(#neonGlow)"
              />
              <rect
                x="6"
                y="26"
                width="5"
                height="5"
                rx="1.5"
                fill="#FB7185"
                opacity={brakeGlowOpacity > 0.2 ? brakeGlowOpacity : 0.3}
                filter={brakeGlowOpacity > 0.5 ? "url(#neonGlow)" : undefined}
              />

              {/* Alloy wheels */}
              {[30, 102].map((wx) => (
                <g key={wx} transform={`translate(${wx}, 42)`}>
                  <circle r="11.5" fill="#0D0C12" stroke="#334155" strokeWidth="2.2" />
                  <circle
                    r="6.5"
                    fill="#1E293B"
                    stroke={isLaunching ? "#2DD4BF" : "#64748B"}
                    strokeWidth="1.2"
                  />
                  <g transform={`rotate(${wheelSpinDeg})`}>
                    <line x1="-5.5" y1="0" x2="5.5" y2="0" stroke="#94A3B8" strokeWidth="1.3" />
                    <line x1="0" y1="-5.5" x2="0" y2="5.5" stroke="#94A3B8" strokeWidth="1.3" />
                  </g>
                  <circle r="2" fill="#E2E8F0" />
                </g>
              ))}
            </g>
          </svg>
        </div>
      </div>
    </div>
  );
};
