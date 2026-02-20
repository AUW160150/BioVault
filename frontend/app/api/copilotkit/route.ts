import {
  CopilotRuntime,
  OpenAIAdapter,
  copilotRuntimeNextJSAppRouterEndpoint,
} from "@copilotkit/runtime";
import OpenAI from "openai";
import { NextRequest } from "next/server";

// No remoteActions — client-side useCopilotAction handles all actions.
// Backend /api/process is called directly by the SSE hook, not via CopilotKit.
const runtime = new CopilotRuntime();

const openaiClient = new OpenAI({
  apiKey: process.env.MINIMAX_API_KEY || "",
  baseURL: process.env.MINIMAX_BASE_URL || "https://api.minimax.io/v1",
});

const serviceAdapter = new OpenAIAdapter({
  openai: openaiClient,
  model: "MiniMax-M2.5",
});

export const POST = async (req: NextRequest) => {
  const { handleRequest } = copilotRuntimeNextJSAppRouterEndpoint({
    runtime,
    serviceAdapter,
    endpoint: "/api/copilotkit",
  });
  return handleRequest(req);
};
