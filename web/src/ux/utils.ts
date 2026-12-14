import { useEffect, useRef, useState } from "react";

export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState<boolean>(() =>
    typeof window !== "undefined"
      ? window.matchMedia("(prefers-reduced-motion: reduce)").matches
      : false,
  );
  useEffect(() => {
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onChange = () => setReduced(mq.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);
  return reduced;
}

/** Smooth 700ms count-up animation for KPI tiles, respecting prefers-reduced-motion. */
export function useAnimatedNumber(target: number, durationMs = 700): number {
  const reduced = usePrefersReducedMotion();
  const [val, setVal] = useState<number>(target);
  const fromRef = useRef<number>(target);

  useEffect(() => {
    if (reduced || durationMs <= 0) {
      fromRef.current = target;
      setVal(target);
      return;
    }
    const startVal = fromRef.current;
    if (Math.abs(startVal - target) < 1e-6) {
      setVal(target);
      return;
    }
    let rafId = 0;
    const startTime = performance.now();
    const tick = (now: number) => {
      const elapsed = now - startTime;
      const t = Math.min(1, elapsed / durationMs);
      // Cubic ease-out
      const eased = 1 - Math.pow(1 - t, 3);
      const next = startVal + (target - startVal) * eased;
      setVal(next);
      if (t < 1) {
        rafId = requestAnimationFrame(tick);
      } else {
        fromRef.current = target;
      }
    };
    rafId = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(rafId);
      fromRef.current = target;
    };
  }, [target, durationMs, reduced]);

  return val;
}

export function fmtCompact(n: number): string {
  if (!Number.isFinite(n)) return "0";
  const abs = Math.abs(n);
  if (abs >= 1_000_000) return `${(n / 1_000_000).toFixed(2)}M`;
  if (abs >= 100_000) return `${(n / 100_000).toFixed(1)} L`;
  if (abs >= 1_000) return Math.round(n).toLocaleString("en-IN");
  return Math.round(n).toLocaleString("en-IN");
}

export function fmtEnergy(kwh: number): string {
  if (!Number.isFinite(kwh)) return "0 kWh/d";
  if (kwh >= 1_000_000) return `${(kwh / 1_000_000).toFixed(2)} GWh/d`;
  if (kwh >= 10_000) return `${(kwh / 1_000).toFixed(1)} MWh/d`;
  return `${Math.round(kwh).toLocaleString("en-IN")} kWh/d`;
}

export function fmtCrore(cr: number): string {
  if (!Number.isFinite(cr)) return "₹0 Cr";
  return `₹${cr.toLocaleString("en-IN", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} Cr`;
}

export const PROVENANCE_STYLES: Record<string, { label: string; cls: string; tip: string }> = {
  OBS: {
    label: "OBS",
    cls: "border-emerald-500/40 bg-emerald-500/10 text-emerald-300",
    tip: "Observed empirical registry/VAHAN/CPO telemetry",
  },
  FCST: {
    label: "FCST",
    cls: "border-sky-400/40 bg-sky-500/10 text-sky-300",
    tip: "Ensemble time-series EV adoption forecast (2027–2035)",
  },
  MODEL: {
    label: "MODEL",
    cls: "border-amber-400/40 bg-amber-500/10 text-amber-300",
    tip: "Modeled capacity/disparity estimate via E2SFCA & LP",
  },
  "FCST/MODEL": {
    label: "FCST/MODEL",
    cls: "border-sky-400/40 bg-sky-500/10 text-sky-300",
    tip: "Modeled demand driven by forecast fleet growth",
  },
  ASSUM: {
    label: "ASSUM",
    cls: "border-purple-400/40 bg-purple-500/10 text-purple-300",
    tip: "Benchmark hardware & DISCOM feeder CapEx assumptions",
  },
  SYNTH: {
    label: "SYNTH",
    cls: "border-slate-500/40 bg-slate-500/10 text-slate-300",
    tip: "Synthetic test baseline",
  },
};

/** Sequential-diverging colorblind-safe disparity scale (teal -> slate-neutral -> amber -> red). */
export const DISPARITY_COLOR_STOPS: [number, string][] = [
  [0.0, "#14B8A6"], // well-supplied teal
  [0.25, "#2DD4BF"],
  [0.45, "#475569"], // balanced neutral
  [0.65, "#F59E0B"], // amber stress
  [0.82, "#EA580C"], // high deficit orange
  [1.0, "#DC2626"], // critical deficit crimson
];
