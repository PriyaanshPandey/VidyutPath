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
            ? "bg-champagne text-[#0E1418]"
            : "text-stone hover:bg-soft-charcoal hover:text-gold-text"
        }`}
      >
        <Info className="h-3.5 w-3.5" />
      </button>

      {open &&
        createPortal(
          <div
            ref={popRef}
            style={{ top: coords.top, left: coords.left, width: 300 }}
            className="ux-fade-up fixed z-[90] rounded border border-ash bg-rail/98 p-3.5 shadow-2xl backdrop-blur-md text-left"
          >
            <div className="flex items-start justify-between gap-2 pb-2 border-b border-ash">
              <div className="text-xs font-bold text-ivory">{spec.title}</div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                aria-label="Close formula info"
                className="text-stone hover:text-ivory"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
            <p className="mt-2 text-[11px] leading-relaxed text-stone">{spec.summary}</p>
            <div className="mt-2.5 rounded bg-graphite border border-ash px-2.5 py-2">
              <div className="text-[10px] font-semibold uppercase tracking-wider text-gold-text mb-1">
                Formula
              </div>
              <div className="text-[11.5px] font-medium text-ivory leading-snug">
                {spec.formula}
              </div>
            </div>
            {spec.liveBreakdown && (
              <div className="mt-2 rounded bg-tint-gold border border-champagne/40 px-2.5 py-1.5 text-[11px] text-ivory tabular-nums">
                {spec.liveBreakdown}
              </div>
            )}
            {spec.sourceNote && (
              <div className="mt-2 text-[10px] text-stone">{spec.sourceNote}</div>
            )}
          </div>,
          document.body,
        )}
    </>
  );
};
