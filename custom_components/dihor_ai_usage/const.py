"""Constants for Dihor AI Usage."""

DOMAIN = "dihor_ai_usage"

CONF_PROVIDER = "provider"
CONF_ACCESS_TOKEN = "access_token"
CONF_REFRESH_TOKEN = "refresh_token"
CONF_ID_TOKEN = "id_token"
CONF_EXPIRES_AT = "expires_at"
CONF_ACCOUNT_ID = "account_id"
CONF_ACCOUNT_EMAIL = "account_email"
CONF_PLAN = "plan"
CONF_UPDATE_INTERVAL = "update_interval"

PROVIDER_CLAUDE = "claude"
PROVIDER_CODEX = "codex"
PROVIDER_NAMES = {PROVIDER_CLAUDE: "Claude", PROVIDER_CODEX: "Codex"}

DEFAULT_UPDATE_INTERVAL = 300  # seconds
MIN_UPDATE_INTERVAL = 60
MAX_UPDATE_INTERVAL = 3600
HTTP_TIMEOUT = 20

# Claude (same OAuth client as Claude Code; only the read-only profile scope)
CLAUDE_CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"
CLAUDE_AUTHORIZE_URL = "https://claude.ai/oauth/authorize"
CLAUDE_TOKEN_URL = "https://console.anthropic.com/v1/oauth/token"
CLAUDE_REDIRECT_URI = "https://console.anthropic.com/oauth/code/callback"
CLAUDE_SCOPES = "user:profile"
CLAUDE_USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
CLAUDE_PROFILE_URL = "https://api.anthropic.com/api/oauth/profile"
CLAUDE_BETA_HEADER = "oauth-2025-04-20"

# Codex / ChatGPT (same OAuth client as Codex CLI)
CODEX_CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"
CODEX_AUTH_BASE_URL = "https://auth.openai.com"
CODEX_DEVICE_VERIFY_URL = "https://auth.openai.com/codex/device"
CODEX_USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"

# Marker attribute so dashboard cards can auto-discover our sensors.
ATTR_INTEGRATION = "integration"
