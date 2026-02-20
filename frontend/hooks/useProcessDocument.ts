"use client";

import { useCallback, useState } from "react";

export interface PipelineStep {
  step: string;
  status: "running" | "complete" | "error" | "flag";
  message: string;
  data: Record<string, unknown>;
  timestamp: number;
}

export interface ValidationCheck {
  name: string;
  passed: boolean;
  detail: string;
}

export interface ValidationResult {
  checks: ValidationCheck[];
  overall_passed: boolean;
  passed_count: number;
  total_count: number;
}

export interface ProcessingOutput {
  fhir_bundle: Record<string, unknown> | null;
  validation: ValidationResult | null;
  extraction_summary: {
    patient_id: string | null;
    hospital: { name?: string; unit?: string };
    diagnosis: string | null;
    regimen: string | null;
    cycles_count: number;
    flags: string[];
    overall_confidence: number | null;
  } | null;
  performance: {
    minimax_ms: number;
    bedrock_ms: number;
    total_tokens: number;
  } | null;
}

const BACKEND_URL = process.env.NEXT_PUBLIC_BACKEND_URL || "http://localhost:8000";

export function useProcessDocument() {
  const [steps, setSteps] = useState<PipelineStep[]>([]);
  const [output, setOutput] = useState<ProcessingOutput>({
    fhir_bundle: null,
    validation: null,
    extraction_summary: null,
    performance: null,
  });
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const reset = useCallback(() => {
    setSteps([]);
    setOutput({ fhir_bundle: null, validation: null, extraction_summary: null, performance: null });
    setIsLoading(false);
    setError(null);
  }, []);

  const processDocument = useCallback(async (file: File) => {
    reset();
    setIsLoading(true);

    const formData = new FormData();
    formData.append("file", file);

    try {
      const response = await fetch(`${BACKEND_URL}/api/process`, {
        method: "POST",
        body: formData,
      }).catch(() => {
        throw new Error(
          `Cannot connect to backend at ${BACKEND_URL}. ` +
          `Start it with: source .venv/bin/activate && uvicorn backend.main:app --reload --port 8000`
        );
      });

      if (!response.ok) {
        const text = await response.text();
        throw new Error(`Backend error ${response.status}: ${text}`);
      }

      if (!response.body) {
        throw new Error("No response body from backend");
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";

        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          const jsonStr = line.slice(6).trim();
          if (!jsonStr) continue;

          try {
            const event = JSON.parse(jsonStr) as {
              step: string;
              status: string;
              message: string;
              data: Record<string, unknown>;
            };

            const pipelineStep: PipelineStep = {
              step: event.step,
              status: event.status as PipelineStep["status"],
              message: event.message,
              data: event.data || {},
              timestamp: Date.now(),
            };

            setSteps((prev) => [...prev, pipelineStep]);

            if (event.step === "complete" && event.status === "complete") {
              const data = event.data as {
                fhir_bundle?: Record<string, unknown>;
                validation?: ValidationResult;
                extraction_summary?: ProcessingOutput["extraction_summary"];
                performance?: ProcessingOutput["performance"];
              };
              setOutput({
                fhir_bundle: data.fhir_bundle ?? null,
                validation: data.validation ?? null,
                extraction_summary: data.extraction_summary ?? null,
                performance: data.performance ?? null,
              });
              setIsLoading(false);
              reader.cancel();
              return;
            }

            if (event.status === "error") {
              setError(event.message);
              setIsLoading(false);
              reader.cancel();
              return;
            }
          } catch {
            // malformed SSE line — skip
          }
        }
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setError(msg);
      setIsLoading(false);
    }
  }, [reset]);

  return { steps, output, isLoading, error, processDocument, reset };
}
