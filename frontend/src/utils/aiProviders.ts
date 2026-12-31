/**
 * The AI providers an organization can use with its own key, as the page AI and data sources offers them.
 * The server's list is backend/app/services/ai_providers.py (issue #75, item 29); keep the ids, endpoints and
 * default models in step with it.
 */
export interface AiProviderPreset {
  id: string;
  /** Short name, for the chat window and messages. */
  name: string;
  /** Text of the option in the provider list. */
  option: string;
  /** Endpoint filled in when the provider is chosen; empty when the customer gives their own. */
  baseUrl: string;
  baseUrlPlaceholder: string;
  /** Claude: the server calls Anthropic's own endpoint only, so the field can't be changed. */
  fixedBaseUrl: boolean;
  defaultModel: string;
  /** Quick picks under the model field. */
  models: string[];
  /** Ollama runs without a key. */
  keyless: boolean;
  keyPlaceholder: string;
}

export const AI_PROVIDERS: AiProviderPreset[] = [
  {
    id: 'groq',
    name: 'Groq',
    option: 'Groq (free tier: GPT-OSS, Qwen)',
    baseUrl: 'https://api.groq.com/openai/v1',
    baseUrlPlaceholder: 'https://api.groq.com/openai/v1',
    fixedBaseUrl: false,
    defaultModel: 'openai/gpt-oss-120b',
    models: ['openai/gpt-oss-120b', 'openai/gpt-oss-20b', 'qwen/qwen3.6-27b'],
    keyless: false,
    keyPlaceholder: 'gsk_...',
  },
  {
    id: 'openai',
    name: 'OpenAI',
    option: 'OpenAI (ChatGPT models)',
    baseUrl: 'https://api.openai.com/v1',
    baseUrlPlaceholder: 'https://api.openai.com/v1',
    fixedBaseUrl: false,
    defaultModel: 'gpt-4o-mini',
    models: ['gpt-4o', 'gpt-4o-mini', 'o3-mini'],
    keyless: false,
    keyPlaceholder: 'sk-...',
  },
  {
    id: 'anthropic',
    name: 'Claude',
    option: 'Anthropic (Claude)',
    baseUrl: 'https://api.anthropic.com',
    baseUrlPlaceholder: 'https://api.anthropic.com',
    fixedBaseUrl: true,
    defaultModel: 'claude-opus-5-5',
    models: ['claude-opus-5-5', 'claude-sonnet-5-5', 'claude-haiku-5-5'],
    keyless: false,
    keyPlaceholder: 'sk-ant-...',
  },
  {
    id: 'azure_openai',
    name: 'Azure OpenAI',
    option: 'Azure OpenAI',
    baseUrl: '',
    baseUrlPlaceholder: 'https://<resource>.openai.azure.com/openai/v1',
    fixedBaseUrl: false,
    defaultModel: '',
    models: [],
    keyless: false,
    keyPlaceholder: 'Azure OpenAI key',
  },
  {
    id: 'ollama',
    name: 'Ollama',
    option: 'Self-hosted Ollama (local)',
    baseUrl: 'http://localhost:11434/v1',
    baseUrlPlaceholder: 'http://localhost:11434/v1',
    fixedBaseUrl: false,
    defaultModel: 'llama3.2',
    models: ['llama3.2', 'qwen2.5-coder', 'mistral', 'deepseek-r1'],
    keyless: true,
    keyPlaceholder: 'Not needed for Ollama',
  },
  {
    id: 'openai_compatible',
    name: 'AI',
    option: 'Other OpenAI-compatible service (Mistral, DeepSeek, OpenRouter, ...)',
    baseUrl: '',
    baseUrlPlaceholder: 'https://api.mistral.ai/v1',
    fixedBaseUrl: false,
    defaultModel: '',
    models: [],
    keyless: false,
    keyPlaceholder: 'API key',
  },
];

/** The preset for a saved provider id; an unknown one is shown as an OpenAI-compatible service, as the server calls it. */
export function getAiProvider(id: string | null | undefined): AiProviderPreset {
  const clean = String(id || '').trim().toLowerCase();
  return AI_PROVIDERS.find((p) => p.id === clean) || AI_PROVIDERS[AI_PROVIDERS.length - 1];
}

/** "Claude (claude-opus-5-5)": which model answers in the copilot chat. */
export function formatAiProviderLabel(provider: string | null | undefined, model: string | null | undefined): string {
  const preset = getAiProvider(provider);
  const modelName = String(model || '').trim() || preset.defaultModel;
  return modelName ? `${preset.name} (${modelName})` : preset.name;
}
