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

/** High-contrast cool-to-warm disparity scale against warm obsidian canvas. */
export const DISPARITY_COLOR_STOPS: [number, string][] = [
  [0.0, "#00D4C6"],  // luminous turquoise (well supplied)
  [0.25, "#22B8CF"], // bright cool cyan
  [0.45, "#5C7CFA"], // crisp cobalt blue (balanced)
  [0.62, "#F59E0B"], // warm amber gold (moderate stress)
  [0.80, "#F97316"], // bright tangerine (high deficit)
  [1.0, "#F43F5E"],  // vivid coral crimson (critical deficit)
];
