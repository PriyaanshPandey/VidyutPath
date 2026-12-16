import React, { useEffect, useRef, useState } from "react";
import { Check } from "lucide-react";
import evBootBg from "../../assets/ev-boot-bg.png";

export interface EvBootMilestones {
  stateData: boolean;
  proposals: boolean;
  mapAnalysis: boolean;
  finalized: boolean;
}

interface EvBootLoaderProps {
  ready: boolean;
  milestones?: EvBootMilestones;
  onComplete: () => void;
}

interface StepDef {
  id: keyof EvBootMilestones;
  label: string;
  targetPct: number;
}

const STEPS: StepDef[] = [
  { id: "stateData", label: "Loading state data", targetPct: 26 },
  { id: "proposals", label: "Processing proposals", targetPct: 54 },
  { id: "mapAnalysis", label: "Preparing map & analysis", targetPct: 82 },
  { id: "finalized", label: "Finalizing workspace", targetPct: 100 },
];

const SHOWCASE_MS = 2700;
const FALLBACK_READY_MS = 6500;
const HOLD_COMPLETE_MS = 280;

function clamp(v: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, v));
}

function easeInOutCubic(x: number): number {
  const t = clamp(x, 0, 1);
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
}

/** 8-dot rotating circular indicator matching the VidyutPath loading screen style. */
const DottedSpinner: React.FC = () => (
  <svg
    viewBox="0 0 20 20"
    className="h-4 w-4 shrink-0 animate-spin"
    style={{ animationDuration: "1.15s" }}
    aria-hidden="true"
  >
    {Array.from({ length: 8 }).map((_, i) => {
      const angle = (i * Math.PI) / 4;
      const cx = 10 + Math.cos(angle) * 6.8;
      const cy = 10 + Math.sin(angle) * 6.8;
      const opacity = 0.25 + (i / 7) * 0.75;
      return <circle key={i} cx={cx} cy={cy} r={1.35} fill="#16A34A" opacity={opacity} />;
    })}
  </svg>
);

export const EvBootLoader: React.FC<EvBootLoaderProps> = ({ ready, milestones, onComplete }) => {
  const [progress, setProgress] = useState<number>(4);
  const [exiting, setExiting] = useState<boolean>(false);

  const readyRef = useRef(ready);
  readyRef.current = ready;

  const milestonesRef = useRef<EvBootMilestones>({
    stateData: milestones?.stateData ?? ready,
    proposals: milestones?.proposals ?? ready,
    mapAnalysis: milestones?.mapAnalysis ?? ready,
    finalized: milestones?.finalized ?? ready,
  });
  milestonesRef.current = {
    stateData: milestones?.stateData ?? ready,
    proposals: milestones?.proposals ?? ready,
    mapAnalysis: milestones?.mapAnalysis ?? ready,
    finalized: milestones?.finalized ?? ready,
  };

  const doneRef = useRef(false);
  const startTimeRef = useRef<number | null>(null);

  const triggerExit = () => {
    if (doneRef.current) return;
    doneRef.current = true;
    setExiting(true);
    window.setTimeout(() => {
      onComplete();
    }, 450);
  };

  useEffect(() => {
    const prefersReduced =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

    if (prefersReduced) {
      setProgress(100);
      const t = window.setTimeout(() => triggerExit(), readyRef.current ? 450 : 1200);
      return () => window.clearTimeout(t);
    }

    let rafId = 0;
    let completeTimer: number | null = null;
    let currentPct = 4;

    const tick = (now: number) => {
      if (doneRef.current) return;
      if (startTimeRef.current === null) {
        startTimeRef.current = now;
      }
      const elapsed = now - startTimeRef.current;
      const timedFraction = easeInOutCubic(elapsed / SHOWCASE_MS);
      const ms = milestonesRef.current;
      const timedFallback = elapsed >= FALLBACK_READY_MS;

      // Determine smooth upper bound allowed by real loading milestones
      let allowedCap = 100;
      if (!readyRef.current && !timedFallback) {
        if (!ms.stateData && elapsed > 450) {
          allowedCap = 22;
        } else if (!ms.proposals && elapsed > 1100) {
          allowedCap = 49;
        } else if (!ms.mapAnalysis) {
          allowedCap = 76;
        } else {
          allowedCap = 91;
        }
      }

      const desiredPct = Math.min(allowedCap, Math.max(4, timedFraction * 100));
      // Smooth exponential damping so bar and percentage glide continuously
      currentPct += (desiredPct - currentPct) * 0.16;
      if (allowedCap === 100 && timedFraction >= 0.995 && currentPct > 98.8) {
        currentPct = 100;
      }

      const rounded = Math.round(currentPct);
      setProgress(rounded);

      if (currentPct >= 100 && (readyRef.current || timedFallback)) {
        if (completeTimer === null) {
          completeTimer = window.setTimeout(() => triggerExit(), HOLD_COMPLETE_MS);
        }
        return;
      }

      rafId = window.requestAnimationFrame(tick);
    };

    rafId = window.requestAnimationFrame(tick);
    return () => {
      window.cancelAnimationFrame(rafId);
      if (completeTimer !== null) window.clearTimeout(completeTimer);
    };
  }, []);

  // Determine status ('done' | 'active' | 'pending') for each of the 4 steps
  const stepStatuses: Array<"done" | "active" | "pending"> = (() => {
    let foundActive = false;
    return STEPS.map((step, idx) => {
      const prevDone = idx === 0 ? true : progress >= STEPS[idx - 1].targetPct;
      const milestoneOk = milestones ? milestones[step.id] : ready;
      const isStepDone =
        progress >= 100 ||
        (progress >= step.targetPct && (idx < 2 || milestoneOk || ready));

      if (isStepDone) return "done";
      if (!foundActive && prevDone) {
        foundActive = true;
        return "active";
      }
      return "pending";
    });
  })();

  return (
    <div
      role="status"
      aria-label="Loading EV Infrastructure Control Room"
      aria-live="polite"
      className={`fixed inset-0 z-50 overflow-hidden bg-[#F3F8F7] transition-opacity duration-500 ${
        exiting ? "opacity-0 pointer-events-none" : "opacity-100"
      }`}
    >
      {/* Full-bleed VidyutPath EV Planning Portal loading artwork background */}
      <img
        src={evBootBg}
        alt=""
        aria-hidden="true"
        className="absolute inset-0 h-full w-full object-cover object-center select-none pointer-events-none"
      />

      {/* Live animated progress bar & step verification docked cleanly in the lower mist band */}
      <div className="relative z-10 flex h-full w-full flex-col items-center justify-end px-4 pb-8 sm:pb-12 md:pb-[7.5vh]">
        <div className="w-full max-w-3xl rounded-2xl bg-[#F4F9F7]/75 px-4 py-3 backdrop-blur-[2px]">
          {/* Progress Bar + Live Numeric Percentage */}
          <div className="flex items-center gap-4">
            <div className="relative h-3 flex-1 overflow-hidden rounded-full bg-[#DCE4E2] shadow-inner">
              <div
                className="h-full rounded-full transition-[width] duration-150 ease-out"
                style={{
                  width: `${progress}%`,
                  background: "linear-gradient(90deg, #167936 0%, #24B44B 58%, #47D16C 100%)",
                  boxShadow: "0 0 10px rgba(36, 180, 75, 0.35)",
                }}
              />
            </div>
            <span className="w-11 text-right text-sm font-bold text-[#167936] tabular-nums">
              {progress}%
            </span>
          </div>

          {/* 4 Live Stage Checkpoints */}
          <div className="mt-4 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 text-xs sm:text-[13px]">
            {STEPS.map((step, idx) => {
              const status = stepStatuses[idx];
              return (
                <React.Fragment key={step.id}>
                  <div className="flex items-center gap-2 transition-colors duration-200">
                    {status === "done" ? (
                      <span className="flex h-4 w-4 shrink-0 items-center justify-center rounded-full bg-[#1C9842] text-white shadow-sm">
                        <Check className="h-2.5 w-2.5 stroke-[3]" />
                      </span>
                    ) : status === "active" ? (
                      <DottedSpinner />
                    ) : (
                      <span className="h-4 w-4 shrink-0 rounded-full border border-[#94A3B8] bg-white/70" />
                    )}
                    <span
                      className={
                        status === "done"
                          ? "font-medium text-[#334155]"
                          : status === "active"
                            ? "font-bold text-[#0F172A]"
                            : "font-normal text-[#64748B]"
                      }
                    >
                      {step.label}
                    </span>
                  </div>
                  {idx < STEPS.length - 1 && (
                    <span className="hidden h-3.5 w-px bg-[#CBD5E1] sm:inline-block" aria-hidden="true" />
                  )}
                </React.Fragment>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
};
