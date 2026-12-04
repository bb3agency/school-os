import "server-only";
import { createHmac } from "node:crypto";
import { isIP } from "node:net";
import { logEvent } from "@/server/log";
import { type KeyValue, MemoryKeyValue } from "@/server/session/kv";
import limits from "./login-protection.json";

/**
 * Per-IP limits and failure backoff on the BFF's own sign-in routes (audit 2026-10-05 P2-07;
 * OWASP API4:2023; ASVS 2.2.1). The API never sees sign-in starts, callbacks or step-up
 * starts, so the BFF limits them itself; on the shared tier the WAF rule `rate-limit-auth`
 * (same budget) is the coarse first line, on dedicated hosts this is the only one.
 *
 * - Fixed window per client IP for every start (sign-in, step-up, support) and callback.
 * - Failed callbacks (state/nonce/PKCE/token refusals, IdP errors, MFA missing, step-up
 *   refusals) are counted per IP; after `free` failures the next attempt waits with an
 *   exponential delay (soft lockout, no account lockout). A successful sign-in clears it.
 * - Per account (FR-IAM-015, ADR-0075): a callback refused AFTER the IdP accepted the
 *   credentials (MFA missing, step-up refused, support refused) also counts against that
 *   identity from any address, and a locked identity gets no session. Only someone holding the
 *   credentials can spend it, so it cannot lock out a victim.
 * - A school office is often one address, so its failures must not stop everybody there
 *   (FR-ACC-076): a sign-in is asked of the API even while the address waits, with the rest of the
 *   wait, and the API lets through who signed in from here before; the later steps of a sign-in and
 *   "confirm it's you" wait only for the person's own failures. The window per address holds for all.
 * - Valkey unreachable: a per-process in-memory limiter takes over (fail closed).
 * - Logs carry `ip_hash` (the same keyed hash as the API, app/core/ratelimit.py) and
 *   `account_hash`, never the address or the subject. Valkey keys hold the hashes only.
 * - Numbers live in `login-protection.json` (invariant 13).
 */
export const AUTH_RATE_LIMITS = {
  /** Starts and callbacks per client IP; equals the WAF `waf_auth_rate_limit_per_5min`. */
  perIp: limits.perIp,
  /** Failed sign-in callbacks per client IP before the delay starts, and its growth. */
  failures: limits.failures,
  /** Failed callbacks of one signed-in identity from any address (FR-IAM-015). */
  accountFailures: limits.accountFailures,
} as const;

type Backoff = typeof limits.failures;

const PREFIX = "sos:rl:v1:bff";

/**
 * The client address behind `trustedHops` proxies (ALB or Caddy append the peer they saw to
 * X-Forwarded-For, so the entry `trustedHops` from the right is the one they vouch for; anything
 * further left came from the client). `unknown` without a usable entry.
 */
export function clientIp(headers: Headers, trustedHops: number): string {
  if (trustedHops <= 0) return "unknown";
  const hops = (headers.get("x-forwarded-for") ?? "")
    .split(",")
    .map((value) => value.trim())
    .filter(Boolean);
  const candidate = hops[hops.length - trustedHops];
  return candidate && isIP(candidate) ? candidate : "unknown";
}

/** The eight groups of an IPv6 address, as the URL parser writes them; null when it cannot. */
function ipv6Groups(ip: string): string[] | null {
  const host = URL.parse(`http://[${ip}]/`)?.hostname.slice(1, -1);
  if (!host) return null;
  const [left = [], right] = host
    .split("::")
    .map((part) => part.split(":").filter((group) => group !== ""));
  if (!right) return left;
  return [...left, ...Array<string>(8 - left.length - right.length).fill("0"), ...right];
}

/**
 * The address as limits count it (FR-ACC-027, FR-QA5-020; `_one_network` in app/core/ratelimit.py):
 * IPv4 as it is, IPv6 without its last 64 bits. One connection has all 2^64 of them, so a guesser
 * would never wait here.
 */
function oneNetwork(ip: string): string {
  const groups = isIP(ip) === 6 ? ipv6Groups(ip) : null;
  if (!groups) return ip;
  if (groups.slice(0, 6).join(":") === "0:0:0:0:0:ffff") {
    return groups
      .slice(6)
      .flatMap((group) => [Number.parseInt(group, 16) >> 8, Number.parseInt(group, 16) & 255])
      .join(".");
  }
  const network = URL.parse(`http://[${groups.slice(0, 4).join(":")}::]/`);
  return `${network?.hostname.slice(1, -1) ?? ip}/64`;
}

/**
 * HMAC-SHA256 of the address, 16 letters a-p (hex written so that it never reads as a number);
 * the same value as the API's (`hex_as_letters`), so one address can be followed in both logs.
 */
export function ipHash(serviceTokenKey: Uint8Array, ip: string): string {
  const derived = createHmac("sha256", serviceTokenKey).update("sos-rate-limit-ip-hash").digest();
  const hex = createHmac("sha256", derived)
    .update(`sos-ip-hash-v1|${oneNetwork(ip)}`)
    .digest("hex");
  return hex
    .slice(0, 16)
    .replace(/./g, (digit) => String.fromCharCode(97 + Number.parseInt(digit, 16)));
}

/** Keyed hash of one identity (issuer + subject), 32 hex characters; never the subject. */
export function accountHash(serviceTokenKey: Uint8Array, issuer: string, subject: string): string {
  const derived = createHmac("sha256", serviceTokenKey).update("sos-rate-limit-account").digest();
  return createHmac("sha256", derived)
    .update(`sos-account-hash-v1|${issuer}|${subject}`)
    .digest("hex")
    .slice(0, 32);
}

/** Whole minutes to tell the person ("try again in N minutes"), at least 1. */
export function retryMinutes(seconds: number): number {
  return Math.max(1, Math.ceil(seconds / 60));
}

export class AuthLimiter {
  private readonly fallback: MemoryKeyValue;

  constructor(
    private readonly kv: KeyValue,
    private readonly now: () => number = Date.now,
  ) {
    this.fallback = new MemoryKeyValue(now);
  }

  private async use<T>(work: (kv: KeyValue) => Promise<T>): Promise<T> {
    try {
      return await work(this.kv);
    } catch {
      logEvent("rate_limit_unavailable");
      return work(this.fallback);
    }
  }

  /** Seconds to wait before this IP may start or finish a sign-in (0 = go ahead). */
  async check(hash: string): Promise<number> {
    return (await this.failureWait(hash)) || this.checkWindow(hash);
  }

  /** Seconds this IP waits after failed sign-ins of anybody there (0 = none). Counts nothing. */
  async failureWait(hash: string): Promise<number> {
    return this.blockedFor(`${PREFIX}:fail:${hash}`);
  }

  /** The limit per window alone: one more request of this IP; seconds to wait, or 0. */
  async checkWindow(hash: string): Promise<number> {
    const { limit, windowS } = AUTH_RATE_LIMITS.perIp;
    const { count, ttlMs } = await this.use((kv) =>
      kv.incr(`${PREFIX}:auth:${hash}`, windowS * 1000),
    );
    if (count <= limit) return 0;
    return Math.max(1, Math.ceil((ttlMs > 0 ? ttlMs : windowS * 1000) / 1000));
  }

  private async blockedFor(base: string): Promise<number> {
    const until = Number((await this.use((kv) => kv.get(`${base}:block`))) ?? 0);
    const now = this.now();
    return until > now ? Math.max(1, Math.ceil((until - now) / 1000)) : 0;
  }

  private async countFailure(base: string, backoff: Backoff): Promise<number> {
    const { free, baseDelayS, maxDelayS, resetAfterS } = backoff;
    const { count } = await this.use((kv) => kv.incr(`${base}:n`, resetAfterS * 1000));
    if (count <= free) return 0;
    const delayS = Math.min(baseDelayS * 2 ** Math.min(count - free - 1, 30), maxDelayS);
    const until = String(this.now() + delayS * 1000);
    await this.use((kv) => kv.set(`${base}:block`, until, { pxMs: delayS * 1000 }));
    return delayS;
  }

  /** Count one failed sign-in from this IP; returns the delay now imposed in seconds. */
  async fail(hash: string): Promise<number> {
    return this.countFailure(`${PREFIX}:fail:${hash}`, AUTH_RATE_LIMITS.failures);
  }

  /** A successful sign-in from this IP clears its failure count. */
  async clear(hash: string): Promise<void> {
    await this.use((kv) => kv.del(`${PREFIX}:fail:${hash}:n`, `${PREFIX}:fail:${hash}:block`));
  }

  /** Seconds this identity still waits before a sign-in may finish (0 = go ahead). */
  async checkAccount(account: string): Promise<number> {
    return this.blockedFor(`${PREFIX}:acct:${account}`);
  }

  /** Count one refused callback of this identity (any address); returns the delay in seconds. */
  async failAccount(account: string): Promise<number> {
    return this.countFailure(`${PREFIX}:acct:${account}`, AUTH_RATE_LIMITS.accountFailures);
  }

  /** A successful sign-in clears this identity's count. */
  async clearAccount(account: string): Promise<void> {
    await this.use((kv) =>
      kv.del(`${PREFIX}:acct:${account}:n`, `${PREFIX}:acct:${account}:block`),
    );
  }
}
