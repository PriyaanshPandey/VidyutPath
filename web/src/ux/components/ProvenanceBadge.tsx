import React from "react";
import { PROVENANCE_STYLES } from "../utils";

export const ProvenanceBadge: React.FC<{ code: string }> = ({ code }) => {
  const spec = PROVENANCE_STYLES[code] ?? PROVENANCE_STYLES.MODEL;
  return (
    <span
      title={spec.tip}
      className={`inline-flex items-center rounded px-1.5 py-0.5 text-[10px] font-semibold tracking-wider border ${spec.cls}`}
    >
      {spec.label}
    </span>
  );
};
