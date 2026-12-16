import React, { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { Document, Image as PdfImage, Page, PDFDownloadLink, StyleSheet, Text, View } from "@react-pdf/renderer";
import QRCode from "qrcode";
import { Download, FileText, RotateCcw, Upload, X } from "lucide-react";
import { uxApi } from "../api";
import type { ProposalDocumentPayload } from "../types";
import { fmtCompact, fmtCrore, fmtEnergy } from "../utils";
import { buildDefaultMhiLogo, buildDefaultStateLogo, resolveStateIso } from "./proposalLogos";

const pdfStyles = StyleSheet.create({
  page: { padding: 28, fontSize: 9.5, fontFamily: "Helvetica", color: "#111827" },
  headerRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    borderBottomWidth: 1.5,
    borderBottomColor: "#292B2D",
    paddingBottom: 10,
    marginBottom: 12,
  },
  logoSlot: {
    width: 108,
    height: 38,
    justifyContent: "center",
    alignItems: "center",
  },
  titleBlock: { flex: 1, paddingHorizontal: 10, textAlign: "center" },
  title: { fontSize: 12, fontWeight: "bold", color: "#191A1C" },
  subtitle: { fontSize: 8.5, color: "#45494A", marginTop: 3 },
  sectionTitle: { fontSize: 10.5, fontWeight: "bold", color: "#292B2D", marginTop: 10, marginBottom: 4 },
  box: { backgroundColor: "#F8FAFC", padding: 8, borderRadius: 4, borderWidth: 0.7, borderColor: "#CBD5E1" },
  row: { flexDirection: "row", borderBottomWidth: 0.5, borderBottomColor: "#E2E8F0", paddingVertical: 3 },
  cell: { flex: 1, fontSize: 8 },
  cellBold: { flex: 1, fontSize: 8, fontWeight: "bold" },
  footer: {
    marginTop: 14,
    paddingTop: 8,
    borderTopWidth: 1,
    borderTopColor: "#CBD5E1",
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
  },
});

const ProposalA4Document: React.FC<{
  payload: ProposalDocumentPayload;
  stateLogo: string | null;
  mhiLogo: string | null;
  qrUrl: string | null;
}> = ({ payload, stateLogo, mhiLogo, qrUrl }) => {
  const { document: doc, doc_hash } = payload;
  return (
    <Document>
      <Page size="A4" style={pdfStyles.page}>
        {/* Header with official State Govt and MHI logo seals */}
        <View style={pdfStyles.headerRow}>
          <View style={pdfStyles.logoSlot}>
            {stateLogo ? (
              <PdfImage src={stateLogo} style={{ maxWidth: 108, maxHeight: 38, objectFit: "contain" }} />
            ) : (
              <Text style={{ fontSize: 7, color: "#64748B" }}>State Govt Logo</Text>
            )}
          </View>
          <View style={pdfStyles.titleBlock}>
            <Text style={pdfStyles.title}>{doc.header.title}</Text>
            <Text style={pdfStyles.subtitle}>
              Ref: {doc.header.reference_no} | FY {doc.header.financial_year} | Date: {doc.header.date}
            </Text>
            <Text style={pdfStyles.subtitle}>
              State: {doc.header.state_name} | Status: {doc.header.status} (v{doc.header.version})
            </Text>
          </View>
          <View style={pdfStyles.logoSlot}>
            {mhiLogo ? (
              <PdfImage src={mhiLogo} style={{ maxWidth: 108, maxHeight: 38, objectFit: "contain" }} />
            ) : (
              <Text style={{ fontSize: 7, color: "#64748B" }}>Agency / MHI Logo</Text>
            )}
          </View>
        </View>

        <Text style={pdfStyles.sectionTitle}>1. Executive Summary</Text>
        <Text style={pdfStyles.box}>{doc.executive_summary}</Text>

        <Text style={pdfStyles.sectionTitle}>2. State EV & Charging Infrastructure Profile</Text>
        <View style={pdfStyles.box}>
          <Text>
            Active EVs: {doc.state_profile.evs.toLocaleString("en-IN")} | Existing Chargers:{" "}
            {doc.state_profile.existing_chargers.toLocaleString("en-IN")}
          </Text>
          <Text style={{ marginTop: 3 }}>
            Effective Charging Supply Capacity: {fmtEnergy(doc.state_profile.effective_supply_kwh_day)} | Public Demand:{" "}
            {fmtEnergy(doc.state_profile.demand_kwh_day)} | Disparity Index: {doc.state_profile.gap_pct}%
          </Text>
          <Text style={{ marginTop: 3, fontWeight: "bold" }}>
            Investment Ask: ₹{doc.state_profile.ask_inr_cr.toFixed(2)} Cr (Model Estimate: ₹{doc.state_profile.model_need_inr_cr.toFixed(2)} Cr)
          </Text>
        </View>

        <Text style={pdfStyles.sectionTitle}>3. Methodology Note</Text>
        <Text style={{ fontSize: 8.5, color: "#334155" }}>
          Disparity Formula: 0.55 x Capacity Deficit + 0.25 x Spatial Coverage Gap + 0.20 x Accessibility Friction. {doc.method_note.description}
        </Text>

        <Text style={pdfStyles.sectionTitle}>4. District-Wise Investment & Charger Table</Text>
        <View style={pdfStyles.box}>
          <View style={pdfStyles.row}>
            <Text style={pdfStyles.cellBold}>District</Text>
            <Text style={pdfStyles.cellBold}>EVs</Text>
            <Text style={pdfStyles.cellBold}>Existing</Text>
            <Text style={pdfStyles.cellBold}>Gap %</Text>
            <Text style={pdfStyles.cellBold}>AC Units</Text>
            <Text style={pdfStyles.cellBold}>DC Units</Text>
            <Text style={pdfStyles.cellBold}>Est. Cost</Text>
          </View>
          {doc.district_table.map((d) => (
            <View key={d.district_code} style={pdfStyles.row} wrap={false}>
              <Text style={pdfStyles.cell}>{d.district_name}</Text>
              <Text style={pdfStyles.cell}>{fmtCompact(d.evs)}</Text>
              <Text style={pdfStyles.cell}>{d.existing_chargers}</Text>
              <Text style={pdfStyles.cell}>{d.gap_pct}%</Text>
              <Text style={pdfStyles.cell}>{d.ac_units}</Text>
              <Text style={pdfStyles.cell}>{d.dc_units}</Text>
              <Text style={pdfStyles.cell}>₹{d.cost_inr_cr.toFixed(2)} Cr</Text>
            </View>
          ))}
        </View>

        <Text style={pdfStyles.sectionTitle}>5. Phasing & Key Assumptions</Text>
        <Text style={pdfStyles.box}>
          {doc.phasing.map((ph) => `${ph.phase}: ${ph.share_pct}% (₹${ph.amount_inr_cr.toFixed(2)} Cr)`).join(" | ")}{"\n"}
          Assumptions: {doc.assumptions}
        </Text>

        <View style={pdfStyles.footer}>
          <View>
            {doc.signatories.map((s) => (
              <Text key={s.role} style={{ fontSize: 8, marginBottom: 4 }}>
                {s.role} — {s.authority}
              </Text>
            ))}
            <Text style={{ fontSize: 7, color: "#64748B", marginTop: 4 }}>
              SHA-256 Integrity Digest: {doc_hash.slice(0, 32)}...
            </Text>
          </View>
          {qrUrl && <PdfImage src={qrUrl} style={{ width: 52, height: 52 }} />}
        </View>
      </Page>
    </Document>
  );
};

export const ProposalPdfModal: React.FC<{
  proposalId: number;
  onClose: () => void;
}> = ({ proposalId, onClose }) => {
  const [payload, setPayload] = useState<ProposalDocumentPayload | null>(null);
  const [stateLogo, setStateLogo] = useState<string | null>(null);
  const [mhiLogo, setMhiLogo] = useState<string | null>(null);
  const [qrUrl, setQrUrl] = useState<string | null>(null);

  const defaultStateLogo = useMemo(() => {
    if (!payload) return null;
    const { state_name, reference_no, state_code } = payload.document.header;
    return buildDefaultStateLogo(state_name, resolveStateIso(state_name, reference_no, state_code));
  }, [payload]);

  const defaultMhiLogo = useMemo(() => buildDefaultMhiLogo(), []);

  const effectiveStateLogo = stateLogo ?? defaultStateLogo;
  const effectiveMhiLogo = mhiLogo ?? defaultMhiLogo;

  useEffect(() => {
    uxApi.getProposalDocument(proposalId).then(async (res) => {
      setPayload(res);
      const qr = await QRCode.toDataURL(
        `VIDYUTPATH|${res.document.header.reference_no}|${res.doc_hash.slice(0, 16)}`,
        { width: 120, margin: 1 },
      );
      setQrUrl(qr);
    });
  }, [proposalId]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose]);

  const handleUpload = (setter: (v: string | null) => void) => (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => setter(typeof reader.result === "string" ? reader.result : null);
    reader.readAsDataURL(file);
  };

  const modalContent = (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Proposal Document Preview"
      onClick={onClose}
      className="pointer-events-auto fixed inset-0 z-[100] flex items-center justify-center bg-black/70 p-4 backdrop-blur-sm"
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="ux-fade-up w-full max-w-4xl max-h-[90vh] overflow-y-auto rounded-md bg-rail border border-ash p-6 shadow-2xl"
      >
        <div className="flex flex-wrap items-center justify-between gap-3 pb-4 border-b border-ash">
          <div className="flex items-center gap-2.5">
            <FileText className="h-5 w-5 text-gold-text" />
            <div>
              <h2 className="text-base font-bold text-ivory">
                Proposal Document Preview & Official A4 Export
              </h2>
              <p className="text-xs text-stone">
                {payload?.document.header.reference_no ?? "Loading..."} · State Govt & MHI logos included (replace optionally before export)
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {payload && (
              <PDFDownloadLink
                document={
                  <ProposalA4Document
                    payload={payload}
                    stateLogo={effectiveStateLogo}
                    mhiLogo={effectiveMhiLogo}
                    qrUrl={qrUrl}
                  />
                }
                fileName={`${payload.document.header.state_name.replace(/\s+/g, "_")}_EVCI_Proposal.pdf`}
                className="flex items-center gap-1.5 rounded bg-champagne px-3.5 py-2 text-xs font-bold text-[#0E1418] hover:bg-ivory hover:text-graphite transition-colors"
              >
                {({ loading }) => (
                  <>
                    <Download className="h-3.5 w-3.5" />
                    <span>{loading ? "Rendering A4 PDF..." : "Download A4 PDF"}</span>
                  </>
                )}
              </PDFDownloadLink>
            )}
            <button
              type="button"
              onClick={onClose}
              aria-label="Close document preview"
              className="cursor-pointer rounded p-2 text-stone hover:text-ivory hover:bg-soft-charcoal"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* Official Agency Logo Slots (pre-populated with State Govt & MHI seals; custom PNG/JPG upload optional) */}
        <div className="mt-4 grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div className="flex items-center justify-between rounded bg-graphite border border-ash px-3 py-2 text-xs">
            <span className="text-stone">State Govt / DISCOM Logo</span>
            <div className="flex items-center gap-2">
              {stateLogo && (
                <button
                  type="button"
                  onClick={() => setStateLogo(null)}
                  className="inline-flex items-center gap-1 text-stone hover:text-ivory"
                  title="Restore default State Govt logo"
                >
                  <RotateCcw className="h-3 w-3" />
                  Reset
                </button>
              )}
              <label className="inline-flex items-center gap-1 text-gold-text cursor-pointer hover:underline">
                <Upload className="h-3.5 w-3.5" />
                {stateLogo ? "Custom PNG/JPG" : "Replace PNG/JPG"}
                <input type="file" accept="image/*" onChange={handleUpload(setStateLogo)} className="hidden" />
              </label>
            </div>
          </div>
          <div className="flex items-center justify-between rounded bg-graphite border border-ash px-3 py-2 text-xs">
            <span className="text-stone">MHI / Scheme Agency Logo</span>
            <div className="flex items-center gap-2">
              {mhiLogo && (
                <button
                  type="button"
                  onClick={() => setMhiLogo(null)}
                  className="inline-flex items-center gap-1 text-stone hover:text-ivory"
                  title="Restore default MHI logo"
                >
                  <RotateCcw className="h-3 w-3" />
                  Reset
                </button>
              )}
              <label className="inline-flex items-center gap-1 text-gold-text cursor-pointer hover:underline">
                <Upload className="h-3.5 w-3.5" />
                {mhiLogo ? "Custom PNG/JPG" : "Replace PNG/JPG"}
                <input type="file" accept="image/*" onChange={handleUpload(setMhiLogo)} className="hidden" />
              </label>
            </div>
          </div>
        </div>

        {payload ? (
          <div className="mt-4 rounded border border-ash bg-white text-slate-900 p-6 space-y-4 shadow-inner">
            <div className="flex items-center justify-between gap-3 border-b-2 border-[#292B2D] pb-3">
              <div className="h-14 w-40 shrink-0 flex items-center justify-center text-[10px] text-slate-500">
                {effectiveStateLogo ? (
                  <img
                    src={effectiveStateLogo}
                    alt={`${payload.document.header.state_name} Government Logo`}
                    className="h-14 w-full object-contain"
                  />
                ) : (
                  <div className="h-12 w-32 border border-dashed border-slate-300 flex items-center justify-center">
                    State Govt Logo
                  </div>
                )}
              </div>
              <div className="text-center px-2 flex-1">
                <div className="text-sm font-bold text-slate-900">{payload.document.header.title}</div>
                <div className="text-xs text-slate-600 mt-0.5 tabular-nums">
                  Ref: <strong>{payload.document.header.reference_no}</strong> · FY {payload.document.header.financial_year} ·{" "}
                  {payload.document.header.state_name}
                </div>
              </div>
              <div className="h-14 w-40 shrink-0 flex items-center justify-center text-[10px] text-slate-500">
                {effectiveMhiLogo ? (
                  <img
                    src={effectiveMhiLogo}
                    alt="MHI Ministry of Heavy Industries Logo"
                    className="h-14 w-full object-contain"
                  />
                ) : (
                  <div className="h-12 w-32 border border-dashed border-slate-300 flex items-center justify-center">
                    MHI / Agency Logo
                  </div>
                )}
              </div>
            </div>

            <div>
              <h3 className="text-xs font-bold uppercase text-[#292B2D] mb-1">1. Executive Summary</h3>
              <p className="text-xs text-slate-700 leading-relaxed">{payload.document.executive_summary}</p>
            </div>

            <div className="grid grid-cols-4 gap-2 rounded bg-slate-50 border border-slate-200 p-3 text-xs tabular-nums">
              <div>
                <div className="text-slate-500 text-[10px]">Active EVs</div>
                <div className="font-bold">{fmtCompact(payload.document.state_profile.evs)}</div>
              </div>
              <div>
                <div className="text-slate-500 text-[10px]">Existing Chargers</div>
                <div className="font-bold">{payload.document.state_profile.existing_chargers}</div>
              </div>
              <div>
                <div className="text-slate-500 text-[10px]">Supply / Demand</div>
                <div className="font-bold">
                  {fmtEnergy(payload.document.state_profile.effective_supply_kwh_day)} /{" "}
                  {fmtEnergy(payload.document.state_profile.demand_kwh_day)}
                </div>
              </div>
              <div>
                <div className="text-slate-500 text-[10px]">Proposal Ask</div>
                <div className="font-bold text-[#292B2D]">{fmtCrore(payload.document.state_profile.ask_inr_cr)}</div>
              </div>
            </div>

            <div>
              <h3 className="text-xs font-bold uppercase text-[#292B2D] mb-1">
                4. District-Wise Investment Schedule ({payload.document.district_table.length} Districts)
              </h3>
              <div className="max-h-56 overflow-y-auto border border-slate-200 rounded">
                <table className="w-full text-left text-xs tabular-nums">
                  <thead className="bg-slate-100 text-slate-700 sticky top-0">
                    <tr>
                      <th className="px-2.5 py-1.5">District</th>
                      <th className="px-2.5 py-1.5">EVs</th>
                      <th className="px-2.5 py-1.5">Chargers</th>
                      <th className="px-2.5 py-1.5">Gap %</th>
                      <th className="px-2.5 py-1.5">AC Units</th>
                      <th className="px-2.5 py-1.5">DC Units</th>
                      <th className="px-2.5 py-1.5 text-right">Est. Cost</th>
                    </tr>
                  </thead>
                  <tbody>
                    {payload.document.district_table.map((d) => (
                      <tr key={d.district_code} className="border-t border-slate-200">
                        <td className="px-2.5 py-1.5 font-medium">{d.district_name}</td>
                        <td className="px-2.5 py-1.5">{fmtCompact(d.evs)}</td>
                        <td className="px-2.5 py-1.5">{d.existing_chargers}</td>
                        <td className="px-2.5 py-1.5">{d.gap_pct}%</td>
                        <td className="px-2.5 py-1.5">{d.ac_units}</td>
                        <td className="px-2.5 py-1.5">{d.dc_units}</td>
                        <td className="px-2.5 py-1.5 text-right">{fmtCrore(d.cost_inr_cr)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="flex items-center justify-between pt-3 border-t border-slate-200 text-xs text-slate-600">
              <div className="space-y-1">
                {payload.document.signatories.map((s) => (
                  <div key={s.role}>
                    <strong>{s.role}:</strong> {s.authority}
                  </div>
                ))}
                <div className="text-[10px] font-mono text-slate-500">SHA-256: {payload.doc_hash}</div>
              </div>
              {qrUrl && <img src={qrUrl} alt="Integrity verification QR" className="h-16 w-16 border border-slate-200 p-0.5" />}
            </div>
          </div>
        ) : (
          <div className="py-12 text-center text-xs text-stone">Loading proposal document...</div>
        )}
      </div>
    </div>
  );

  return typeof document !== "undefined" ? createPortal(modalContent, document.body) : modalContent;
};
