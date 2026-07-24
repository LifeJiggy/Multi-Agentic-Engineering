/**
 * Authentication providers for the Multi-Agent Engineering System SDK.
 *
 * Supports API key, JWT with auto-refresh, and no-auth modes.
 *
 * @example
 * ```ts
 * import { APIKeyAuth, JWTAuth } from "@multi-agent/sdk";
 *
 * const auth = new APIKeyAuth("sk-my-key");
 * const headers = await auth.getHeaders();
 *
 * const jwtAuth = new JWTAuth({
 *   accessToken: "eyJ...",
 *   refreshToken: "refresh-token",
 *   tokenEndpoint: "https://auth.example.com/token",
 * });
 * ```
 */

import { AuthenticationError } from "./errors.js";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface AuthProvider {
  /** Get authorization headers to attach to requests. */
  getHeaders(): Promise<Record<string, string>>;
  /** Called when a request fails with 401 to attempt re-authentication. */
  onAuthFailure?(): Promise<void>;
  /** Clean up resources (timers, etc.). */
  destroy?(): void;
}

export interface TokenInfo {
  accessToken: string;
  refreshToken?: string;
  expiresAt?: number;
  tokenType?: string;
}

// ---------------------------------------------------------------------------
// API Key Authentication
// ---------------------------------------------------------------------------

/**
 * Simple API key authentication.
 *
 * Attaches the key as a Bearer token in the Authorization header.
 *
 * @example
 * ```ts
 * const auth = new APIKeyAuth("sk-my-key");
 * const headers = await auth.getHeaders();
 * // { Authorization: "Bearer sk-my-key" }
 * ```
 */
export class APIKeyAuth implements AuthProvider {
  private readonly apiKey: string;
  private readonly headerName: string;
  private readonly headerPrefix: string;

  constructor(apiKey: string, opts?: { headerName?: string; headerPrefix?: string }) {
    if (!apiKey) {
      throw new AuthenticationError("API key cannot be empty");
    }
    this.apiKey = apiKey;
    this.headerName = opts?.headerName ?? "Authorization";
    this.headerPrefix = opts?.headerPrefix ?? "Bearer ";
  }

  async getHeaders(): Promise<Record<string, string>> {
    return { [this.headerName]: `${this.headerPrefix}${this.apiKey}` };
  }
}

// ---------------------------------------------------------------------------
// JWT Authentication with auto-refresh
// ---------------------------------------------------------------------------

export interface JWTAuthConfig {
  accessToken: string;
  refreshToken?: string;
  tokenEndpoint?: string;
  refreshEndpoint?: string;
  clientId?: string;
  clientSecret?: string;
  autoRefresh?: boolean;
  refreshBufferMs?: number;
}

/**
 * JWT authentication with automatic token refresh.
 *
 * Monitors token expiry and refreshes before expiration using a refresh token.
 *
 * @example
 * ```ts
 * const auth = new JWTAuth({
 *   accessToken: "eyJ...",
 *   refreshToken: "refresh-token",
 *   tokenEndpoint: "https://auth.example.com/token",
 * });
 *
 * // Headers are automatically refreshed when expired
 * const headers = await auth.getHeaders();
 * ```
 */
export class JWTAuth implements AuthProvider {
  private tokenInfo: TokenInfo;
  private readonly config: JWTAuthConfig;
  private readonly refreshBufferMs: number;
  private refreshPromise: Promise<void> | null = null;
  private refreshTimer: ReturnType<typeof setTimeout> | null = null;
  private onTokenRefresh?: (token: TokenInfo) => void;

  constructor(config: JWTAuthConfig, onTokenRefresh?: (token: TokenInfo) => void) {
    if (!config.accessToken) {
      throw new AuthenticationError("Access token cannot be empty");
    }
    this.config = config;
    this.refreshBufferMs = config.refreshBufferMs ?? 60_000;
    this.onTokenRefresh = onTokenRefresh;

    this.tokenInfo = {
      accessToken: config.accessToken,
      refreshToken: config.refreshToken,
      tokenType: "Bearer",
    };

    this.scheduleRefresh();
  }

  async getHeaders(): Promise<Record<string, string>> {
    if (this.isExpired() && this.config.autoRefresh) {
      await this.refresh();
    }
    return {
      Authorization: `${this.tokenInfo.tokenType ?? "Bearer"} ${this.tokenInfo.accessToken}`,
    };
  }

  onAuthFailure(): Promise<void> {
    if (this.config.autoRefresh) {
      return this.refresh();
    }
    throw new AuthenticationError("Authentication failed and auto-refresh is disabled");
  }

  destroy(): void {
    if (this.refreshTimer !== null) {
      clearTimeout(this.refreshTimer);
      this.refreshTimer = null;
    }
  }

  /** Get the current access token (useful for debugging). */
  getAccessToken(): string {
    return this.tokenInfo.accessToken;
  }

  /** Get the current refresh token. */
  getRefreshToken(): string | undefined {
    return this.tokenInfo.refreshToken;
  }

  /** Manually update tokens (e.g., after an external login flow). */
  setTokens(tokenInfo: Partial<TokenInfo>): void {
    if (tokenInfo.accessToken) {
      this.tokenInfo.accessToken = tokenInfo.accessToken;
    }
    if (tokenInfo.refreshToken !== undefined) {
      this.tokenInfo.refreshToken = tokenInfo.refreshToken;
    }
    if (tokenInfo.expiresAt !== undefined) {
      this.tokenInfo.expiresAt = tokenInfo.expiresAt;
    }
    this.scheduleRefresh();
  }

  private isExpired(): boolean {
    if (!this.tokenInfo.expiresAt) return false;
    return Date.now() >= this.tokenInfo.expiresAt - this.refreshBufferMs;
  }

  private scheduleRefresh(): void {
    if (this.refreshTimer !== null) {
      clearTimeout(this.refreshTimer);
      this.refreshTimer = null;
    }

    if (!this.config.autoRefresh || !this.tokenInfo.expiresAt) return;

    const delayMs = Math.max(0, this.tokenInfo.expiresAt - Date.now() - this.refreshBufferMs);
    this.refreshTimer = setTimeout(() => {
      this.refresh().catch(() => {
        // Refresh failure will be handled on next getHeaders() call
      });
    }, delayMs);
  }

  private async refresh(): Promise<void> {
    if (this.refreshPromise) return this.refreshPromise;
    this.refreshPromise = this.doRefresh();
    try {
      await this.refreshPromise;
    } finally {
      this.refreshPromise = null;
    }
  }

  private async doRefresh(): Promise<void> {
    if (!this.tokenInfo.refreshToken) {
      throw new AuthenticationError("No refresh token available");
    }

    const endpoint = this.config.refreshEndpoint ?? this.config.tokenEndpoint;
    if (!endpoint) {
      throw new AuthenticationError("No token endpoint configured for refresh");
    }

    const body: Record<string, string> = {
      grant_type: "refresh_token",
      refresh_token: this.tokenInfo.refreshToken,
    };
    if (this.config.clientId) body.client_id = this.config.clientId;
    if (this.config.clientSecret) body.client_secret = this.config.clientSecret;

    const response = await fetch(endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams(body).toString(),
    });

    if (!response.ok) {
      const errorBody = await response.text().catch(() => "Unknown error");
      throw new AuthenticationError(`Token refresh failed: ${errorBody}`, {
        statusCode: response.status,
      });
    }

    const data = (await response.json()) as {
      access_token: string;
      refresh_token?: string;
      expires_in?: number;
      token_type?: string;
    };

    this.tokenInfo = {
      accessToken: data.access_token,
      refreshToken: data.refresh_token ?? this.tokenInfo.refreshToken,
      expiresAt: data.expires_in ? Date.now() + data.expires_in * 1000 : undefined,
      tokenType: data.token_type ?? "Bearer",
    };

    this.onTokenRefresh?.(this.tokenInfo);
    this.scheduleRefresh();
  }
}

// ---------------------------------------------------------------------------
// No-auth provider
// ---------------------------------------------------------------------------

/** No-op authentication provider for unauthenticated requests. */
export class NoAuth implements AuthProvider {
  async getHeaders(): Promise<Record<string, string>> {
    return {};
  }
}
