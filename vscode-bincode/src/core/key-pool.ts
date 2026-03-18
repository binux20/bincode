/* ═══════════════════════════════════════════════════════════════
   BinCode v2.0 — Smart Key Pool
   Rate limiting with cooldown and fair distribution
   ═══════════════════════════════════════════════════════════════ */

import { KeyState } from "./types";

export interface KeyPoolConfig {
  maxRpmTotal: number;      // Total requests per minute across all keys
  cooldownSeconds: number;  // Cooldown after 429 error
  onWait?: (ms: number, keyIndex: number) => void;
  onKeyExhausted?: (keyIndex: number) => void;
  onKeyRecovered?: (keyIndex: number) => void;
}

export class KeyPool {
  private keys: KeyState[] = [];
  private config: KeyPoolConfig;

  constructor(apiKeys: string[], config?: Partial<KeyPoolConfig>) {
    this.config = {
      maxRpmTotal: config?.maxRpmTotal || 9,
      cooldownSeconds: config?.cooldownSeconds || 60,
      onWait: config?.onWait,
      onKeyExhausted: config?.onKeyExhausted,
      onKeyRecovered: config?.onKeyRecovered,
    };

    this.setKeys(apiKeys);
  }

  // ─── Configuration ───

  setKeys(apiKeys: string[]): void {
    // Preserve existing state for keys that remain
    const existingMap = new Map(this.keys.map((k) => [k.key, k]));

    this.keys = apiKeys.map((key, index) => {
      const existing = existingMap.get(key);
      if (existing) {
        return { ...existing, index };
      }
      return {
        key,
        index,
        usageTimestamps: [],
        cooldownUntil: 0,
        totalRequests: 0,
        errors: 0,
      };
    });
  }

  setMaxRpmTotal(rpm: number): void {
    this.config.maxRpmTotal = Math.max(1, Math.floor(rpm));
  }

  // ─── Key Management ───

  /**
   * Get limit per key based on total RPM and key count
   */
  private perKeyLimit(): number {
    const n = Math.max(1, this.keys.length);
    return Math.max(1, Math.floor(this.config.maxRpmTotal / n));
  }

  /**
   * Clean old timestamps and check available slots for a key
   */
  private getAvailableSlots(keyState: KeyState): number {
    const now = Date.now();
    
    // Remove timestamps older than 1 minute
    keyState.usageTimestamps = keyState.usageTimestamps.filter(
      (t) => t > now - 60000
    );

    // Check cooldown
    if (keyState.cooldownUntil > now) {
      return 0;
    }

    return Math.max(0, this.perKeyLimit() - keyState.usageTimestamps.length);
  }

  /**
   * Calculate when a key will next be available
   */
  private nextAvailableAt(keyState: KeyState): number {
    const now = Date.now();
    
    // Clean timestamps
    keyState.usageTimestamps = keyState.usageTimestamps
      .filter((t) => t > now - 60000)
      .sort((a, b) => a - b);

    // If in cooldown, return cooldown end
    if (keyState.cooldownUntil > now) {
      return keyState.cooldownUntil;
    }

    // If under limit, available now
    if (keyState.usageTimestamps.length < this.perKeyLimit()) {
      return now;
    }

    // Otherwise, available when oldest timestamp expires
    const oldest = keyState.usageTimestamps[0] || now;
    return oldest + 60000;
  }

  /**
   * Mark a key as rate-limited (429 error)
   */
  mark429(keyIndex: number, seconds?: number): void {
    const key = this.keys[keyIndex];
    if (!key) return;

    const cooldownMs = (seconds || this.config.cooldownSeconds) * 1000;
    key.cooldownUntil = Date.now() + cooldownMs;
    key.errors++;

    this.config.onKeyExhausted?.(keyIndex);
  }

  /**
   * Record usage of a key
   */
  private recordUsage(keyState: KeyState): void {
    keyState.usageTimestamps.push(Date.now());
    keyState.totalRequests++;
  }

  // ─── Acquire Keys ───

  /**
   * Try to get an available key immediately
   */
  tryTake(): { key: string; index: number } | null {
    if (this.keys.length === 0) return null;

    // Find key with most available slots
    let bestKey: KeyState | null = null;
    let bestSlots = 0;

    for (const keyState of this.keys) {
      const slots = this.getAvailableSlots(keyState);
      if (slots > bestSlots) {
        bestSlots = slots;
        bestKey = keyState;
      }
    }

    if (bestKey && bestSlots > 0) {
      this.recordUsage(bestKey);
      return { key: bestKey.key, index: bestKey.index };
    }

    return null;
  }

  /**
   * Get a key, waiting if necessary
   */
  async take(): Promise<{ key: string; index: number }> {
    if (this.keys.length === 0) {
      throw new Error("No API keys configured");
    }

    // Try immediate
    const immediate = this.tryTake();
    if (immediate) return immediate;

    // Find soonest available
    let soonestTime = Infinity;
    let soonestKey: KeyState | null = null;

    for (const keyState of this.keys) {
      const availableAt = this.nextAvailableAt(keyState);
      if (availableAt < soonestTime) {
        soonestTime = availableAt;
        soonestKey = keyState;
      }
    }

    if (!soonestKey) {
      throw new Error("No keys available");
    }

    // Wait
    const waitMs = Math.max(0, soonestTime - Date.now());
    if (waitMs > 0) {
      this.config.onWait?.(waitMs, soonestKey.index);
      await this.sleep(waitMs);
    }

    // Re-check and record
    this.recordUsage(soonestKey);
    
    // Check if key recovered from cooldown
    if (soonestKey.cooldownUntil && soonestKey.cooldownUntil <= Date.now()) {
      soonestKey.cooldownUntil = 0;
      this.config.onKeyRecovered?.(soonestKey.index);
    }

    return { key: soonestKey.key, index: soonestKey.index };
  }

  /**
   * Take a specific key by index (for sub-agents)
   */
  async takeByIndex(index: number): Promise<{ key: string; index: number }> {
    const keyState = this.keys[index];
    if (!keyState) {
      throw new Error(`Key index ${index} not found`);
    }

    // Check availability
    const slots = this.getAvailableSlots(keyState);
    if (slots > 0) {
      this.recordUsage(keyState);
      return { key: keyState.key, index: keyState.index };
    }

    // Wait for this specific key
    const availableAt = this.nextAvailableAt(keyState);
    const waitMs = Math.max(0, availableAt - Date.now());
    
    if (waitMs > 0) {
      this.config.onWait?.(waitMs, index);
      await this.sleep(waitMs);
    }

    this.recordUsage(keyState);
    return { key: keyState.key, index: keyState.index };
  }

  // ─── Status ───

  /**
   * Get current status of all keys
   */
  getStatus(): {
    total: number;
    available: number;
    inCooldown: number;
    keys: Array<{
      index: number;
      slots: number;
      cooldownRemaining: number;
      totalRequests: number;
      errors: number;
    }>;
  } {
    const now = Date.now();
    let available = 0;
    let inCooldown = 0;

    const keys = this.keys.map((k) => {
      const slots = this.getAvailableSlots(k);
      const cooldownRemaining = Math.max(0, k.cooldownUntil - now);
      
      if (cooldownRemaining > 0) {
        inCooldown++;
      } else if (slots > 0) {
        available++;
      }

      return {
        index: k.index,
        slots,
        cooldownRemaining,
        totalRequests: k.totalRequests,
        errors: k.errors,
      };
    });

    return {
      total: this.keys.length,
      available,
      inCooldown,
      keys,
    };
  }

  /**
   * Get total available slots across all keys
   */
  getTotalAvailableSlots(): number {
    return this.keys.reduce((sum, k) => sum + this.getAvailableSlots(k), 0);
  }

  /**
   * Check if any key is available immediately
   */
  hasAvailable(): boolean {
    return this.keys.some((k) => this.getAvailableSlots(k) > 0);
  }

  /**
   * Get time until next available slot (ms)
   */
  getWaitTime(): number {
    if (this.hasAvailable()) return 0;

    let soonest = Infinity;
    for (const k of this.keys) {
      const availableAt = this.nextAvailableAt(k);
      if (availableAt < soonest) {
        soonest = availableAt;
      }
    }

    return Math.max(0, soonest - Date.now());
  }

  // ─── Utilities ───

  private sleep(ms: number): Promise<void> {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  /**
   * Reset all usage tracking
   */
  reset(): void {
    for (const k of this.keys) {
      k.usageTimestamps = [];
      k.cooldownUntil = 0;
      k.totalRequests = 0;
      k.errors = 0;
    }
  }
}

// ─── Factory ───
export function createKeyPool(
  apiKeys: string[],
  config?: Partial<KeyPoolConfig>
): KeyPool {
  return new KeyPool(apiKeys, config);
}
