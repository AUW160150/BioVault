"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { CopilotPopup } from "@copilotkit/react-ui";
import "@copilotkit/react-ui/styles.css";
import { useCopilotAction, useCopilotReadable } from "@copilotkit/react-core";
import { useProcessDocument, PipelineStep, ValidationCheck } from "../hooks/useProcessDocument";

// ── Colours (matching brand palette) ─────────────────────────────────────────
const C = {
  accent: "#00d4aa",
  warning: "#f59e0b",
  error: "#ef4444",
  text: "#e2e8f0",
  muted: "#94a3b8",
  border: "#1e293b",
  panelBg: "#111827",
  pageBg: "#0a0f1e",
};

// ── Step icon helper ──────────────────────────────────────────────────────────
function StepIcon({ status }: { status: PipelineStep["status"] }) {
  if (status === "running")
    return <span className="animate-pulse-dot" style={{ color: C.accent }}>⏳</span>;
  if (status === "complete") return <span style={{ color: C.accent }}>✅</span>;
  if (status === "error") return <span style={{ color: C.error }}>❌</span>;
  if (status === "flag") return <span style={{ color: C.warning }}>⚠️</span>;
  return <span>•</span>;
}

// ── JSON syntax highlighter (simple) ─────────────────────────────────────────
function HighlightedJSON({
  data,
  flaggedDoses,
}: {
  data: unknown;
  flaggedDoses: Set<string>;
}) {
  const json = JSON.stringify(data, null, 2);
  const lines = json.split("\n");

  return (
    <pre
      style={{
        fontFamily: "var(--font-geist-mono), monospace",
        fontSize: "11px",
        lineHeight: 1.6,
        color: C.text,
      }}
    >
      {lines.map((line, i) => {
        let colored = line;

        // icd10 code values
        if (/"code":\s*"[A-Z]\d/.test(line)) {
          colored = line.replace(/"([A-Z]\d{2}[\w.]*)"/, (m, c) =>
            `"<span class="json-icd10">${c}</span>"`
          );
        }

        // dose numbers — flag if variance
        if (/"dose_mg":\s*\d/.test(line)) {
          const numMatch = line.match(/"dose_mg":\s*(\d+)/);
          if (numMatch) {
            const val = numMatch[1];
            const cls = flaggedDoses.has(val) ? "json-dose-flagged" : "json-number";
            colored = line.replace(
              /"dose_mg":\s*(\d+)/,
              `"dose_mg": <span class="${cls}">${val}</span>`
            );
          }
        }

        // string values
        if (!colored.includes("<span")) {
          colored = colored
            .replace(/"([^"]+)":\s*"([^"]*)"/, (_, k, v) =>
              `"<span class="json-key">${k}</span>": "<span class="json-string">${v}</span>"`
            )
            .replace(/:\s*(true|false)/, (_, b) =>
              `: <span class="json-bool">${b}</span>`
            )
            .replace(/:\s*(null)/, `: <span class="json-null">null</span>`)
            .replace(/"([^"]+)":/, (_, k) =>
              `"<span class="json-key">${k}</span>":`
            );
        }

        return (
          <span
            key={i}
            dangerouslySetInnerHTML={{ __html: colored + "\n" }}
          />
        );
      })}
    </pre>
  );
}

// ── Validation row ────────────────────────────────────────────────────────────
function ValidationRow({ check }: { check: ValidationCheck }) {
  return (
    <div
      className="flex items-start gap-3 py-2 px-3 rounded animate-slide-in"
      style={{
        background: check.passed
          ? "rgba(0, 212, 170, 0.05)"
          : "rgba(239, 68, 68, 0.05)",
        borderLeft: `2px solid ${check.passed ? C.accent : C.error}`,
      }}
    >
      <span className="text-base mt-0.5">{check.passed ? "✅" : "❌"}</span>
      <div className="flex-1 min-w-0">
        <span
          style={{ color: check.passed ? C.accent : C.error, fontWeight: 600 }}
          className="text-sm"
        >
          {check.name}
        </span>
        <p style={{ color: C.muted }} className="text-xs mt-0.5 leading-relaxed">
          {check.detail}
        </p>
      </div>
    </div>
  );
}

// ── Main Page ─────────────────────────────────────────────────────────────────
export default function BioVaultPage() {
  const { steps, output, isLoading, error, processDocument, reset } =
    useProcessDocument();

  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const activityRef = useRef<HTMLDivElement>(null);

  // Auto-scroll activity log
  const scrollActivity = useCallback(() => {
    if (activityRef.current) {
      activityRef.current.scrollTop = activityRef.current.scrollHeight;
    }
  }, []);

  // Preload the demo image on mount
  useEffect(() => {
    const loadDemoImage = async () => {
      try {
        const res = await fetch("/demo-chart.jpeg");
        if (!res.ok) return;
        const blob = await res.blob();
        const demoFile = new File([blob], "baba_chemo_chart.jpeg", {
          type: "image/jpeg",
        });
        setFile(demoFile);
        setPreview(URL.createObjectURL(blob));
      } catch {
        // Demo image unavailable — user can upload manually
      }
    };
    loadDemoImage();
  }, []);

  const handleFileSelect = useCallback((selected: File) => {
    setFile(selected);
    setPreview(URL.createObjectURL(selected));
    reset();
  }, [reset]);

  const handleDrop = useCallback(
    (e: React.DragEvent) => {
      e.preventDefault();
      setDragging(false);
      const dropped = e.dataTransfer.files[0];
      if (dropped && dropped.type.startsWith("image/")) {
        handleFileSelect(dropped);
      }
    },
    [handleFileSelect]
  );

  const handleProcess = useCallback(async () => {
    if (!file) return;
    await processDocument(file);
    scrollActivity();
  }, [file, processDocument, scrollActivity]);

  // Build flagged dose set for highlighting
  const flaggedDoses = new Set<string>();
  if (output.validation) {
    const doseCheck = output.validation.checks.find(
      (c) => c.name === "Dose Consistency" && !c.passed
    );
    if (doseCheck) {
      const matches = doseCheck.detail.match(/\d+(?:\.\d+)?mg/g) || [];
      matches.forEach((m) => flaggedDoses.add(m.replace("mg", "")));
    }
  }

  // ── CopilotKit: give the AI context about current findings ──────────────
  useCopilotReadable({
    description: "Current BioVault pipeline output and findings",
    value: {
      isLoading,
      hasResults: !!output.fhir_bundle,
      extraction_summary: output.extraction_summary,
      validation: output.validation,
      safety_flags: steps
        .filter((s) => s.status === "flag")
        .map((s) => s.message),
      pipeline_steps: steps.map((s) => ({
        step: s.step,
        status: s.status,
        message: s.message,
      })),
    },
  });

  useCopilotAction({
    name: "explain_findings",
    description:
      "Explain the BioVault clinical findings, safety flags, and dose analysis in plain language",
    parameters: [
      {
        name: "aspect",
        type: "string",
        description:
          "Which aspect to explain: 'dose_variance', 'icd10', 'validation', 'overall'",
        required: false,
      },
    ],
    handler: async ({ aspect }) => {
      const summary = output.extraction_summary;
      const val = output.validation;
      if (!summary) return "No document has been processed yet.";

      const flagMessages = steps
        .filter((s) => s.status === "flag")
        .map((s) => s.message)
        .join("; ");

      return [
        `Patient: ${summary.patient_id} | Diagnosis: ${summary.diagnosis} | Regimen: ${summary.regimen}`,
        `Cycles extracted: ${summary.cycles_count}`,
        `Safety flags: ${flagMessages || "None"}`,
        `Validation: ${val?.passed_count}/${val?.total_count} checks passed`,
        `Overall confidence: ${((summary.overall_confidence ?? 0) * 100).toFixed(0)}%`,
        aspect === "dose_variance"
          ? "Dose variance occurs when the same drug is given at different doses across cycles without documented clinical rationale."
          : "",
      ]
        .filter(Boolean)
        .join("\n");
    },
  });

  // ── Render ─────────────────────────────────────────────────────────────────
  return (
    <div
      className="flex h-screen overflow-hidden"
      style={{ background: C.pageBg }}
    >
      {/* ── LEFT PANEL ─────────────────────────────────────────────────────── */}
      <div
        className="flex flex-col w-2/5 min-w-80 border-r overflow-y-auto"
        style={{ borderColor: C.border, background: C.panelBg }}
      >
        {/* Header */}
        <div className="p-6 border-b" style={{ borderColor: C.border }}>
          <div className="flex items-center gap-2 mb-1">
            <span className="text-2xl">🧬</span>
            <h1
              className="text-2xl font-bold tracking-tight"
              style={{ color: C.accent }}
            >
              BioVault
            </h1>
          </div>
          <p style={{ color: C.muted }} className="text-sm">
            Clinical Document Intelligence
          </p>
          <p style={{ color: C.muted }} className="text-xs mt-1">
            Handwritten chemotherapy chart extraction &amp; safety validation
          </p>
        </div>

        {/* Upload zone */}
        <div className="p-5 flex-1">
          <label className="block text-xs font-semibold uppercase tracking-widest mb-3" style={{ color: C.muted }}>
            Clinical Document
          </label>

          <div
            className="relative rounded-lg border-2 border-dashed cursor-pointer transition-all duration-200"
            style={{
              borderColor: dragging ? C.accent : C.border,
              background: dragging
                ? "rgba(0, 212, 170, 0.04)"
                : "rgba(255,255,255,0.01)",
              minHeight: "200px",
            }}
            onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={handleDrop}
            onClick={() => fileInputRef.current?.click()}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept="image/jpeg,image/png,image/gif,image/webp"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) handleFileSelect(f);
              }}
            />

            {preview ? (
              <div className="p-3">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={preview}
                  alt="Chart preview"
                  className="w-full rounded object-contain max-h-64"
                />
                <p className="text-center text-xs mt-2" style={{ color: C.muted }}>
                  {file?.name} ({file ? (file.size / 1024).toFixed(0) : 0} KB)
                </p>
              </div>
            ) : (
              <div className="flex flex-col items-center justify-center h-48 gap-2">
                <span className="text-3xl">📄</span>
                <p style={{ color: C.muted }} className="text-sm text-center px-4">
                  Drag &amp; drop chart image or click to browse
                </p>
                <p style={{ color: C.border }} className="text-xs">
                  JPEG · PNG · WebP · max 20MB
                </p>
              </div>
            )}
          </div>

          {/* Process button */}
          <button
            className="w-full mt-4 py-3 rounded-lg font-semibold text-sm transition-all duration-200 disabled:opacity-40 disabled:cursor-not-allowed"
            style={{
              background: isLoading ? C.accent + "80" : C.accent,
              color: "#0a0f1e",
            }}
            onClick={handleProcess}
            disabled={!file || isLoading}
          >
            {isLoading ? (
              <span className="flex items-center justify-center gap-2">
                <span className="animate-spin">⚙️</span> Processing...
              </span>
            ) : (
              "⚡ Process Document"
            )}
          </button>

          {error && (
            <div
              className="mt-3 p-3 rounded-lg text-xs"
              style={{ background: "rgba(239, 68, 68, 0.1)", color: C.error, border: `1px solid ${C.error}30` }}
            >
              {error}
            </div>
          )}

          {/* Stats bar */}
          {output.performance && (
            <div
              className="mt-4 p-3 rounded-lg grid grid-cols-3 gap-2 text-center"
              style={{ background: "#0d1424", border: `1px solid ${C.border}` }}
            >
              <div>
                <p className="text-xs" style={{ color: C.muted }}>MiniMax</p>
                <p className="font-mono text-sm" style={{ color: C.accent }}>
                  {output.performance.minimax_ms}ms
                </p>
              </div>
              <div>
                <p className="text-xs" style={{ color: C.muted }}>Bedrock</p>
                <p className="font-mono text-sm" style={{ color: C.accent }}>
                  {output.performance.bedrock_ms}ms
                </p>
              </div>
              <div>
                <p className="text-xs" style={{ color: C.muted }}>Tokens</p>
                <p className="font-mono text-sm" style={{ color: C.accent }}>
                  {output.performance.total_tokens.toLocaleString()}
                </p>
              </div>
            </div>
          )}

          {/* Extraction summary */}
          {output.extraction_summary && (
            <div
              className="mt-4 p-3 rounded-lg space-y-1.5 text-xs"
              style={{ background: "#0d1424", border: `1px solid ${C.border}` }}
            >
              <p style={{ color: C.muted }} className="uppercase tracking-widest text-xs font-semibold mb-2">
                Summary
              </p>
              <div className="flex justify-between">
                <span style={{ color: C.muted }}>Hospital</span>
                <span style={{ color: C.text }} className="text-right max-w-[60%] truncate">
                  {output.extraction_summary.hospital?.name || "—"}
                </span>
              </div>
              <div className="flex justify-between">
                <span style={{ color: C.muted }}>Regimen</span>
                <span style={{ color: C.accent }}>
                  {output.extraction_summary.regimen || "—"}
                </span>
              </div>
              <div className="flex justify-between">
                <span style={{ color: C.muted }}>Cycles</span>
                <span style={{ color: C.text }}>
                  {output.extraction_summary.cycles_count}
                </span>
              </div>
              <div className="flex justify-between">
                <span style={{ color: C.muted }}>Confidence</span>
                <span
                  style={{
                    color:
                      (output.extraction_summary.overall_confidence ?? 0) > 0.8
                        ? C.accent
                        : C.warning,
                  }}
                >
                  {(
                    (output.extraction_summary.overall_confidence ?? 0) * 100
                  ).toFixed(0)}
                  %
                </span>
              </div>
              <div className="flex justify-between">
                <span style={{ color: C.muted }}>Patient ID</span>
                <span
                  style={{ color: "#64748b", fontFamily: "monospace" }}
                  className="text-xs"
                >
                  {output.extraction_summary.patient_id?.slice(0, 16) || "—"}
                </span>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* ── RIGHT PANEL ────────────────────────────────────────────────────── */}
      <div className="flex flex-col flex-1 min-w-0 overflow-hidden">

        {/* ── TOP: Agent Activity ─────────────────────────────────────────── */}
        <div
          className="border-b"
          style={{ borderColor: C.border, height: "240px" }}
        >
          <div
            className="flex items-center justify-between px-5 py-3 border-b"
            style={{ borderColor: C.border }}
          >
            <div className="flex items-center gap-2">
              <span style={{ color: C.accent }}>⚡</span>
              <h2 className="font-semibold text-sm" style={{ color: C.text }}>
                Agent Activity
              </h2>
            </div>
            <span className="text-xs" style={{ color: C.muted }}>
              {steps.length} events
            </span>
          </div>

          <div
            ref={activityRef}
            className="overflow-y-auto h-full pb-3"
            style={{ maxHeight: "192px" }}
          >
            {steps.length === 0 && (
              <div className="flex items-center justify-center h-full">
                <p style={{ color: C.border }} className="text-sm">
                  Upload a chart and click Process to begin
                </p>
              </div>
            )}
            {steps.map((step, i) => (
              <div
                key={i}
                className="flex items-start gap-2 px-5 py-1.5 animate-slide-in hover:bg-white/[0.02] transition-colors"
              >
                <StepIcon status={step.status} />
                <p
                  className="text-xs leading-relaxed flex-1"
                  style={{
                    color:
                      step.status === "error"
                        ? C.error
                        : step.status === "flag"
                        ? C.warning
                        : step.status === "running"
                        ? C.muted
                        : C.text,
                  }}
                >
                  {step.message}
                </p>
                <span
                  className="text-xs shrink-0"
                  style={{ color: C.border, fontFamily: "monospace" }}
                >
                  {new Date(step.timestamp).toLocaleTimeString("en", {
                    hour12: false,
                    hour: "2-digit",
                    minute: "2-digit",
                    second: "2-digit",
                  })}
                </span>
              </div>
            ))}
          </div>
        </div>

        {/* ── MIDDLE + BOTTOM: 50/50 split ────────────────────────────────── */}
        <div className="flex flex-1 min-h-0">

          {/* ── MIDDLE: Structured Output (FHIR JSON) ────────────────────── */}
          <div
            className="flex flex-col w-1/2 border-r min-h-0"
            style={{ borderColor: C.border }}
          >
            <div
              className="flex items-center justify-between px-5 py-3 border-b shrink-0"
              style={{ borderColor: C.border }}
            >
              <div className="flex items-center gap-2">
                <span style={{ color: C.accent }}>📋</span>
                <h2 className="font-semibold text-sm" style={{ color: C.text }}>
                  FHIR R4 Output
                </h2>
              </div>
              {output.fhir_bundle && (
                <button
                  className="text-xs px-2 py-1 rounded transition-colors"
                  style={{
                    color: C.accent,
                    border: `1px solid ${C.accent}40`,
                    background: "transparent",
                  }}
                  onClick={() => {
                    navigator.clipboard.writeText(
                      JSON.stringify(output.fhir_bundle, null, 2)
                    );
                  }}
                >
                  Copy
                </button>
              )}
            </div>

            <div
              className="flex-1 overflow-y-auto p-4 min-h-0"
              style={{ background: "#070d1a" }}
            >
              {output.fhir_bundle ? (
                <HighlightedJSON
                  data={output.fhir_bundle}
                  flaggedDoses={flaggedDoses}
                />
              ) : (
                <div className="flex items-center justify-center h-full">
                  <div className="text-center">
                    <p
                      className="text-4xl mb-3"
                      style={{ filter: "grayscale(100%) opacity(0.3)" }}
                    >
                      📋
                    </p>
                    <p style={{ color: C.border }} className="text-sm">
                      FHIR output will appear here
                    </p>
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* ── BOTTOM: Safety Validation ─────────────────────────────────── */}
          <div className="flex flex-col w-1/2 min-h-0">
            <div
              className="flex items-center justify-between px-5 py-3 border-b shrink-0"
              style={{ borderColor: C.border }}
            >
              <div className="flex items-center gap-2">
                <span>🛡️</span>
                <h2 className="font-semibold text-sm" style={{ color: C.text }}>
                  Safety Validation
                </h2>
              </div>
              {output.validation && (
                <span
                  className="text-xs font-bold px-2.5 py-1 rounded-full"
                  style={{
                    background: output.validation.overall_passed
                      ? "rgba(0, 212, 170, 0.15)"
                      : "rgba(245, 158, 11, 0.15)",
                    color: output.validation.overall_passed
                      ? C.accent
                      : C.warning,
                    border: `1px solid ${
                      output.validation.overall_passed
                        ? C.accent + "40"
                        : C.warning + "40"
                    }`,
                  }}
                >
                  {output.validation.overall_passed
                    ? `✓ PASSED ${output.validation.passed_count}/${output.validation.total_count}`
                    : `⚠ REVIEW ${output.validation.passed_count}/${output.validation.total_count}`}
                </span>
              )}
            </div>

            <div className="flex-1 overflow-y-auto p-4 space-y-2 min-h-0">
              {output.validation ? (
                output.validation.checks.map((check, i) => (
                  <ValidationRow key={i} check={check} />
                ))
              ) : (
                <div className="flex items-center justify-center h-full">
                  <div className="text-center">
                    <p
                      className="text-4xl mb-3"
                      style={{ filter: "grayscale(100%) opacity(0.3)" }}
                    >
                      🛡️
                    </p>
                    <p style={{ color: C.border }} className="text-sm">
                      Validation results will appear here
                    </p>
                    <div className="mt-4 space-y-1">
                      {[
                        "PII De-identification",
                        "ICD-10 Code Validity",
                        "Dose Consistency",
                        "FHIR R4 Schema",
                        "Drug Name Standardization",
                      ].map((name) => (
                        <div
                          key={name}
                          className="flex items-center gap-2 text-xs"
                          style={{ color: C.border }}
                        >
                          <span>○</span>
                          <span>{name}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* ── CopilotKit floating assistant ──────────────────────────────────── */}
      <CopilotPopup
        instructions={`You are the BioVault clinical AI assistant. 
You have access to the current document processing results including extraction data, 
FHIR output, and safety validation findings. 
Help the user understand clinical findings, explain dose variances, ICD-10 codes, 
and FHIR structure. Be precise and clinically accurate. 
Context: ${JSON.stringify({
          has_results: !!output.fhir_bundle,
          diagnosis: output.extraction_summary?.diagnosis,
          flags: steps.filter(s => s.status === "flag").map(s => s.message),
        })}`}
        labels={{
          title: "BioVault AI",
          initial:
            "Hello! I can explain the clinical findings, dose analysis, or ICD-10 codes from the processed chart. What would you like to know?",
        }}
      />
    </div>
  );
}
