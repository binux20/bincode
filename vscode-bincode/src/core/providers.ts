/**
 * Provider registry — mirrors the Python CLI's PRESET_PROVIDERS.
 *
 * Each entry describes a provider's connection parameters so the
 * extension can talk to any backend the CLI supports.
 */

export type ProviderKind =
  | "openai"
  | "openai_compatible"
  | "anthropic"
  | "gemini"
  | "codex_cli";

export interface ProviderDef {
  /** Unique identifier (matches Python CLI key). */
  id: string;
  /** Human-readable label shown in QuickPick. */
  name: string;
  /** Backend protocol. */
  kind: ProviderKind;
  /** Base URL for API requests. */
  baseUrl: string;
  /** Default model when none is selected. */
  defaultModel: string;
  /** Environment variable that holds the API key. */
  apiKeyEnv?: string;
  /** A built-in default key ("openai" for OnlySQ quick start). */
  defaultApiKey?: string;
  /** Whether this provider accepts API keys. */
  supportsApiKey: boolean;
  /** Whether this provider supports OAuth flows. */
  supportsOAuth: boolean;
}

export const PROVIDERS: ProviderDef[] = [
  {
    id: "onlysq",
    name: "OnlySQ",
    kind: "openai_compatible",
    baseUrl: "https://api.onlysq.ru/ai/openai",
    defaultModel: "gpt-4o-mini",
    apiKeyEnv: "ONLYSQ_API_KEY",
    defaultApiKey: "openai",
    supportsApiKey: true,
    supportsOAuth: false,
  },
  {
    id: "openai",
    name: "OpenAI",
    kind: "openai",
    baseUrl: "https://api.openai.com",
    defaultModel: "gpt-4o-mini",
    apiKeyEnv: "OPENAI_API_KEY",
    supportsApiKey: true,
    supportsOAuth: false,
  },
  {
    id: "anthropic",
    name: "Anthropic",
    kind: "anthropic",
    baseUrl: "https://api.anthropic.com/v1",
    defaultModel: "claude-3-5-sonnet-latest",
    apiKeyEnv: "ANTHROPIC_API_KEY",
    supportsApiKey: true,
    supportsOAuth: false,
  },
  {
    id: "gemini",
    name: "Google Gemini",
    kind: "gemini",
    baseUrl: "https://generativelanguage.googleapis.com/v1beta",
    defaultModel: "gemini-2.0-flash",
    apiKeyEnv: "GOOGLE_API_KEY",
    supportsApiKey: true,
    supportsOAuth: true,
  },
  {
    id: "gemini-subscription",
    name: "Gemini (Subscription / OAuth)",
    kind: "gemini",
    baseUrl: "https://generativelanguage.googleapis.com/v1beta",
    defaultModel: "gemini-2.0-flash",
    supportsApiKey: false,
    supportsOAuth: true,
  },
  {
    id: "mistral",
    name: "Mistral AI",
    kind: "openai_compatible",
    baseUrl: "https://api.mistral.ai",
    defaultModel: "mistral-small-latest",
    apiKeyEnv: "MISTRAL_API_KEY",
    supportsApiKey: true,
    supportsOAuth: false,
  },
  {
    id: "groq",
    name: "Groq",
    kind: "openai_compatible",
    baseUrl: "https://api.groq.com/openai",
    defaultModel: "llama-3.3-70b-versatile",
    apiKeyEnv: "GROQ_API_KEY",
    supportsApiKey: true,
    supportsOAuth: false,
  },
  {
    id: "openrouter",
    name: "OpenRouter",
    kind: "openai_compatible",
    baseUrl: "https://openrouter.ai/api",
    defaultModel: "openai/gpt-4o-mini",
    apiKeyEnv: "OPENROUTER_API_KEY",
    supportsApiKey: true,
    supportsOAuth: false,
  },
  {
    id: "together",
    name: "Together AI",
    kind: "openai_compatible",
    baseUrl: "https://api.together.xyz",
    defaultModel: "meta-llama/Llama-3.3-70B-Instruct-Turbo",
    apiKeyEnv: "TOGETHER_API_KEY",
    supportsApiKey: true,
    supportsOAuth: false,
  },
  {
    id: "fireworks",
    name: "Fireworks AI",
    kind: "openai_compatible",
    baseUrl: "https://api.fireworks.ai/inference",
    defaultModel: "accounts/fireworks/models/deepseek-r1",
    apiKeyEnv: "FIREWORKS_API_KEY",
    supportsApiKey: true,
    supportsOAuth: false,
  },
  {
    id: "deepseek",
    name: "DeepSeek",
    kind: "openai_compatible",
    baseUrl: "https://api.deepseek.com",
    defaultModel: "deepseek-chat",
    apiKeyEnv: "DEEPSEEK_API_KEY",
    supportsApiKey: true,
    supportsOAuth: false,
  },
  {
    id: "xai",
    name: "xAI (Grok)",
    kind: "openai_compatible",
    baseUrl: "https://api.x.ai",
    defaultModel: "grok-2-latest",
    apiKeyEnv: "XAI_API_KEY",
    supportsApiKey: true,
    supportsOAuth: false,
  },
  {
    id: "perplexity",
    name: "Perplexity",
    kind: "openai_compatible",
    baseUrl: "https://api.perplexity.ai",
    defaultModel: "sonar",
    apiKeyEnv: "PERPLEXITY_API_KEY",
    supportsApiKey: true,
    supportsOAuth: false,
  },
  {
    id: "ollama",
    name: "Ollama (Local)",
    kind: "openai_compatible",
    baseUrl: "http://127.0.0.1:11434",
    defaultModel: "qwen2.5-coder:7b",
    supportsApiKey: false,
    supportsOAuth: false,
  },
  {
    id: "chatgpt-cli",
    name: "ChatGPT CLI (Codex)",
    kind: "codex_cli",
    baseUrl: "codex://local",
    defaultModel: "gpt-5",
    supportsApiKey: false,
    supportsOAuth: false,
  },
  {
    id: "chatgpt-subscription",
    name: "ChatGPT (Subscription / Bridge)",
    kind: "openai_compatible",
    baseUrl: "http://127.0.0.1:3030/v1",
    defaultModel: "gpt-4o-mini",
    supportsApiKey: false,
    supportsOAuth: false,
  },
  {
    id: "perplexity-subscription",
    name: "Perplexity (Subscription / Bridge)",
    kind: "openai_compatible",
    baseUrl: "http://127.0.0.1:3030/v1",
    defaultModel: "sonar",
    supportsApiKey: false,
    supportsOAuth: false,
  },
];

/** Look up a provider definition by id. */
export function getProvider(id: string): ProviderDef | undefined {
  return PROVIDERS.find((p) => p.id === id);
}

/** The default provider when none is configured. */
export const DEFAULT_PROVIDER_ID = "onlysq";
