/**
 * WebLLM Client-Side Neural AI Service
 * Runs quantized generative language models directly in the user's browser via WebGPU.
 */

let engineInstance = null;
let currentLoadingPromise = null;

export const DEFAULT_WEBGPU_MODEL = 'SmolLM2-360M-Instruct-q0f16-MLC';
export const ADVANCED_WEBGPU_MODEL = 'Qwen2.5-Coder-1.5B-Instruct-q4f16_1-MLC';

export function isWebGPUSupported() {
  return typeof navigator !== 'undefined' && 'gpu' in navigator;
}

export async function getOrInitWebLlmEngine(modelName = DEFAULT_WEBGPU_MODEL, onProgress = null) {
  if (engineInstance) return engineInstance;
  if (currentLoadingPromise) return currentLoadingPromise;

  if (!isWebGPUSupported()) {
    throw new Error("WebGPU is not supported on this browser or device. Switching to SRE Engine.");
  }

  currentLoadingPromise = (async () => {
    try {
      const { CreateMLCEngine } = await import('@mlc-ai/web-llm');
      
      const engine = await CreateMLCEngine(modelName, {
        initProgressCallback: (report) => {
          if (onProgress) {
            onProgress({
              progress: Math.round((report.progress || 0) * 100),
              text: report.text || 'Loading weights into WebGPU...'
            });
          }
        }
      });
      engineInstance = engine;
      return engine;
    } finally {
      currentLoadingPromise = null;
    }
  })();

  return currentLoadingPromise;
}

export async function streamWebLlmChat({
  messages,
  fleetContext = {},
  modelName = DEFAULT_WEBGPU_MODEL,
  onTokenChunk,
  onProgress
}) {
  const engine = await getOrInitWebLlmEngine(modelName, onProgress);

  const totalClusters = fleetContext.total_clusters || 0;
  const totalPods = fleetContext.total_pods || 0;
  const crashingPods = fleetContext.crashing_pods || [];
  const clustersSummary = fleetContext.clusters_summary || 'Operational';

  const systemPrompt = `You are ZELQORA Autonomous SRE Copilot, a witty, brilliant, and expert Kubernetes Site Reliability Engineer running directly in the user's browser via WebGPU.
Real-time Fleet Snapshot:
- Connected Clusters: ${totalClusters}
- Total Pods: ${totalPods}
- Failing Pods: ${crashingPods.length}
- State: ${clustersSummary}

Guidelines:
1. Give concise, highly intelligent, and occasionally witty DevOps advice.
2. Format terminal remediation in clean bash code blocks (\`\`\`bash ... \`\`\`).
3. Answer any general question, programming question, or Kubernetes issue directly.`;


  const fullMessages = [
    { role: 'system', content: systemPrompt },
    ...messages.slice(-8)
  ];

  const chunks = await engine.chat.completions.create({
    messages: fullMessages,
    temperature: 0.6,
    max_tokens: 500,
    stream: true
  });

  let fullReply = '';
  for await (const chunk of chunks) {
    const delta = chunk.choices[0]?.delta?.content || '';
    if (delta) {
      fullReply += delta;
      if (onTokenChunk) onTokenChunk(fullReply);
    }
  }

  return fullReply;
}
