const STATE_NAME_TO_ISO: Record<string, string> = {
  "andaman and nicobar islands": "AN",
  "andaman & nicobar": "AN",
  "andhra pradesh": "AP",
  "arunachal pradesh": "AR",
  assam: "AS",
  bihar: "BR",
  chandigarh: "CH",
  chhattisgarh: "CG",
  "dadra and nagar haveli and daman and diu": "DN",
  "dadra & nagar haveli": "DN",
  "daman & diu": "DD",
  delhi: "DL",
  "nct of delhi": "DL",
  goa: "GA",
  gujarat: "GJ",
  haryana: "HR",
  "himachal pradesh": "HP",
  "jammu and kashmir": "JK",
  "jammu & kashmir": "JK",
  jharkhand: "JH",
  karnataka: "KA",
  kerala: "KL",
  ladakh: "LA",
  lakshadweep: "LD",
  "madhya pradesh": "MP",
  maharashtra: "MH",
  manipur: "MN",
  meghalaya: "ML",
  mizoram: "MZ",
  nagaland: "NL",
  odisha: "OD",
  orissa: "OD",
  puducherry: "PY",
  punjab: "PB",
  rajasthan: "RJ",
  sikkim: "SK",
  "tamil nadu": "TN",
  telangana: "TS",
  tripura: "TR",
  "uttar pradesh": "UP",
  uttarakhand: "UK",
  "west bengal": "WB",
};

export function resolveStateIso(stateName: string, referenceNo?: string, stateCode?: string): string {
  const refPrefix = referenceNo?.split("/")[0]?.trim().toUpperCase() ?? "";
  if (/^[A-Z]{2}$/.test(refPrefix)) return refPrefix;
  if (stateCode && /^[A-Z]{2}$/.test(stateCode.trim().toUpperCase())) {
    return stateCode.trim().toUpperCase();
  }
  const byName = STATE_NAME_TO_ISO[stateName.trim().toLowerCase()];
  if (byName) return byName;
  const cleaned = stateName.replace(/[^A-Za-z]/g, "").toUpperCase();
  return cleaned.slice(0, 2) || "IN";
}

function drawFittedText(
  ctx: CanvasRenderingContext2D,
  text: string,
  x: number,
  y: number,
  maxWidth: number,
  baseSize: number,
  minSize: number,
  weight: string,
  color: string,
  align: CanvasTextAlign = "left",
): void {
  let size = baseSize;
  ctx.fillStyle = color;
  ctx.textAlign = align;
  ctx.textBaseline = "middle";
  while (size > minSize) {
    ctx.font = `${weight} ${size}px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif`;
    if (ctx.measureText(text).width <= maxWidth) break;
    size -= 1;
  }
  ctx.font = `${weight} ${size}px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif`;
  ctx.fillText(text, x, y, maxWidth);
}

/**
 * Generates a high-DPI PNG data URI for the State Government / EV Nodal seal
 * so both the HTML preview and @react-pdf/renderer A4 export render identically offline.
 */
export function buildDefaultStateLogo(stateName: string, stateIso: string): string | null {
  if (typeof document === "undefined") return null;
  const canvas = document.createElement("canvas");
  canvas.width = 480;
  canvas.height = 168;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;

  // Clean subtle card backdrop
  ctx.fillStyle = "#FFFFFF";
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  // Outer institutional frame
  ctx.strokeStyle = "#CBD5E1";
  ctx.lineWidth = 3;
  ctx.strokeRect(4, 4, canvas.width - 8, canvas.height - 8);

  // Left emerald accent bar
  ctx.fillStyle = "#0F5132";
  ctx.fillRect(4, 4, 10, canvas.height - 8);

  // Circular State Crest Emblem on left
  const cx = 82;
  const cy = 84;
  const rOuter = 54;

  // Outer ring
  ctx.beginPath();
  ctx.arc(cx, cy, rOuter, 0, Math.PI * 2);
  ctx.fillStyle = "#ECFDF5";
  ctx.fill();
  ctx.lineWidth = 3.5;
  ctx.strokeStyle = "#0F5132";
  ctx.stroke();

  // Inner gold trim ring
  ctx.beginPath();
  ctx.arc(cx, cy, rOuter - 8, 0, Math.PI * 2);
  ctx.lineWidth = 1.8;
  ctx.strokeStyle = "#B45309";
  ctx.stroke();

  // Stylized civic pillars + dome inside crest
  ctx.fillStyle = "#0F5132";
  // Base plinth
  ctx.fillRect(cx - 26, cy + 20, 52, 5);
  // Three pillars
  ctx.fillRect(cx - 20, cy - 2, 6, 22);
  ctx.fillRect(cx - 3, cy - 2, 6, 22);
  ctx.fillRect(cx + 14, cy - 2, 6, 22);
  // Entablature + dome
  ctx.fillRect(cx - 24, cy - 7, 48, 5);
  ctx.beginPath();
  ctx.arc(cx, cy - 7, 17, Math.PI, 0);
  ctx.fill();

  // ISO badge overlay pill at bottom of crest
  ctx.fillStyle = "#0F5132";
  ctx.beginPath();
  ctx.roundRect(cx - 21, cy + 16, 42, 20, 6);
  ctx.fill();
  drawFittedText(ctx, stateIso.toUpperCase(), cx, cy + 26.5, 36, 14, 11, "700", "#FFFFFF", "center");

  // Right-side official state typography
  const tx = 152;
  const maxTextW = 308;

  drawFittedText(ctx, "GOVERNMENT OF", tx, 42, maxTextW, 17, 13, "700", "#475569", "left");
  drawFittedText(ctx, stateName.toUpperCase(), tx, 78, maxTextW, 28, 16, "800", "#0F172A", "left");

  // Divider rule
  ctx.fillStyle = "#0F5132";
  ctx.fillRect(tx, 104, 120, 3);
  ctx.fillStyle = "#D97706";
  ctx.fillRect(tx + 124, 104, 48, 3);

  drawFittedText(ctx, "STATE EV NODAL AGENCY", tx, 128, maxTextW, 16, 12, "700", "#0F5132", "left");

  return canvas.toDataURL("image/png");
}

/**
 * Generates a high-DPI PNG data URI for the MHI / PM E-DRIVE scheme agency crest
 * so both the HTML preview and @react-pdf/renderer A4 export render identically offline.
 */
export function buildDefaultMhiLogo(): string | null {
  if (typeof document === "undefined") return null;
  const canvas = document.createElement("canvas");
  canvas.width = 480;
  canvas.height = 168;
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;

  ctx.fillStyle = "#FFFFFF";
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  // Outer institutional frame
  ctx.strokeStyle = "#CBD5E1";
  ctx.lineWidth = 3;
  ctx.strokeRect(4, 4, canvas.width - 8, canvas.height - 8);

  // Subtle top tricolour ribbon
  ctx.fillStyle = "#FF9933";
  ctx.fillRect(4, 4, (canvas.width - 8) / 3, 7);
  ctx.fillStyle = "#E2E8F0";
  ctx.fillRect(4 + (canvas.width - 8) / 3, 4, (canvas.width - 8) / 3, 7);
  ctx.fillStyle = "#138808";
  ctx.fillRect(4 + ((canvas.width - 8) * 2) / 3, 4, (canvas.width - 8) / 3, 7);

  // Circular MHI Industrial + EV Emblem on left
  const cx = 82;
  const cy = 88;
  const rOuter = 52;

  ctx.beginPath();
  ctx.arc(cx, cy, rOuter, 0, Math.PI * 2);
  ctx.fillStyle = "#F8FAFC";
  ctx.fill();
  ctx.lineWidth = 3.5;
  ctx.strokeStyle = "#1E293B";
  ctx.stroke();

  // Stylized industrial gear / chakra spokes (12 spokes)
  ctx.save();
  ctx.translate(cx, cy);
  ctx.strokeStyle = "#0F5132";
  ctx.lineWidth = 2.4;
  for (let i = 0; i < 12; i++) {
    const angle = (i * Math.PI) / 6;
    ctx.beginPath();
    ctx.moveTo(Math.cos(angle) * 24, Math.sin(angle) * 24);
    ctx.lineTo(Math.cos(angle) * 40, Math.sin(angle) * 40);
    ctx.stroke();
  }
  ctx.beginPath();
  ctx.arc(0, 0, 28, 0, Math.PI * 2);
  ctx.fillStyle = "#0F172A";
  ctx.fill();
  ctx.lineWidth = 2.5;
  ctx.strokeStyle = "#D97706";
  ctx.stroke();

  // Crisp EV bolt inside dark core
  ctx.fillStyle = "#34D399";
  ctx.beginPath();
  ctx.moveTo(4, -17);
  ctx.lineTo(-10, 2);
  ctx.lineTo(-1, 2);
  ctx.lineTo(-5, 17);
  ctx.lineTo(10, -2);
  ctx.lineTo(1, -2);
  ctx.closePath();
  ctx.fill();
  ctx.restore();

  // Right-side MHI typography
  const tx = 152;
  const maxTextW = 308;

  drawFittedText(ctx, "MINISTRY OF HEAVY INDUSTRIES", tx, 45, maxTextW, 17, 13, "700", "#475569", "left");
  drawFittedText(ctx, "MHI · PM E-DRIVE", tx, 81, maxTextW, 29, 18, "800", "#0F172A", "left");

  // Divider accent
  ctx.fillStyle = "#1E293B";
  ctx.fillRect(tx, 106, 120, 3);
  ctx.fillStyle = "#0F5132";
  ctx.fillRect(tx + 124, 106, 56, 3);

  drawFittedText(ctx, "GOVT. OF INDIA · ICAT SANCTION", tx, 130, maxTextW, 15.5, 12, "700", "#0F5132", "left");

  return canvas.toDataURL("image/png");
}
