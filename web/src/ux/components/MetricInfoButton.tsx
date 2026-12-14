import React, { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Info, X } from "lucide-react";

export interface MetricFormulaSpec {
  title: string;
  summary: string;
  formula: string;
  liveBreakdown?: string;
  sourceNote?: string;
}

export const MetricInfoButton: React.FC<{
  spec: MetricFormulaSpec;
  align?: "left" | "right";
}> = ({ spec, align = "right" }) => {
  const btnRef = useRef<HTMLButtonElement | null>(null);
  const popRef = useRef<HTMLDivElement | null>(null);
  const [open, setOpen] = useState(false);
  const [coords, setCoords] = useState<{ top: number; left: number }>({ top: 0, left: 0 });

  const updatePos = () => {
    const el = btnRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const width = 300;
    const margin = 12;
    let left = align === "right" ? rect.right + 10 : rect.left - width - 10;
    if (left + width > window.innerWidth - margin) {
      left = Math.max(margin, rect.left - width - 10);
    }
    if (left < margin) {
      left = Math.min(window.innerWidth - width - margin, rect.right + 10);
    }
    const top = Math.max(16, Math.min(window.innerHeight - 230, rect.top - 12));
    setCoords({ top, left });
  };

  useEffect(() => {
    if (!open) return;
    updatePos();
    const onDocClick = (e: MouseEvent) => {
      if (
        popRef.current &&
        !popRef.current.contains(e.target as Node) &&
        btnRef.current &&
        !btnRef.current.contains(e.target as Node)
      ) {
        setOpen(false);
      }
    };
    const onEsc = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("mousedown", onDocClick);
    window.addEventListener("keydown", onEsc);
    return () => {
      window.removeEventListener("mousedown", onDocClick);
      window.removeEventListener("keydown", onEsc);
    };
  }, [open]);

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          setOpen((v) => !v);
        }}
        aria-label={`Explain ${spec.title} formula`}
        title={`Formula & definition: ${spec.title}`}
        className={`inline-flex h-4 w-4 items-center justify-center rounded-full transition-colors ${
          open
            ? "bg-[#2DD4BF] text-[#0E1217]"
            : "text-[#8B98A5] hover:bg-white/10 hover:text-[#2DD4BF]"
        }`}
      >
        <Info className="h-3.5 w-3.5" />
      </button>

      {open &&
        createPortal(
          <div
            ref={popRef}
            style={{ top: coords.top, left: coords.left, width: 300 }}
            className="ux-fade-up fixed z-[90] rounded-xl border border-teal-400/35 bg-[#151B22]/98 p-3.5 shadow-2xl backdrop-blur-xl text-left"
          >
            <div className="flex items-start justify-between gap-2 pb-2 border-b border-white/10">
              <div className="text-xs font-bold text-[#E6EDF3]">{spec.title}</div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                aria-label="Close formula info"
                className="text-[#8B98A5] hover:text-[#E6EDF3]"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
            <p className="mt-2 text-[11px] leading-relaxed text-[#8B98A5]">{spec.summary}</p>
            <div className="mt-2.5 rounded-lg bg-[#0E1217] border border-white/10 px-2.5 py-2">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-[#2DD4BF] mb-1">
                Formula
              </div>
              <div className="text-[11.5px] font-medium text-[#E6EDF3] leading-snug">
                {spec.formula}
              </div>
            </div>
            {spec.liveBreakdown && (
              <div className="mt-2 rounded-lg bg-teal-500/10 border border-teal-400/25 px-2.5 py-1.5 text-[11px] text-teal-200 tabular-nums">
                {spec.liveBreakdown}
              </div>
            )}
            {spec.sourceNote && (
              <div className="mt-2 text-[10px] text-[#8B98A5]/80">{spec.sourceNote}</div>
            )}
          </div>,
          document.body,
        )}
    </>
  );
};
