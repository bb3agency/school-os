// @vitest-environment node
import { describe, expect, it } from "vitest";
import { testEnv } from "@/test/server-env";
import { ConfigError, loadAuthConfig } from "./config";

function problemsOf(env: Record<string, string | undefined>): string[] {
  try {
    loadAuthConfig(env);
    return [];
  } catch (error) {
    if (error instanceof ConfigError) return [...error.problems];
    throw error;
  }
}

describe("loadAuthConfig (SEC-004, SEC-006)", () => {
  it("accepts a complete https configuration with secure cookies", () => {
    const config = loadAuthConfig(testEnv());
    expect(config.secureCookies).toBe(true);
    expect(config.platformEnabled).toBe(true);
  });

  it("NFR-PRD-006: refuses an https deployment whose browsers could not upload a file", () => {
    for (const value of [undefined, "", "http://files.example", "sos-prod-files"]) {
      expect(problemsOf(testEnv({ FILES_ORIGIN: value }))).toEqual([
        "FILES_ORIGIN must be the https origin of the file storage",
      ]);
    }
    const local = { APP_BASE_URL: "http://localhost:3000", FILES_ORIGIN: "http://localhost:8333" };
    expect(problemsOf(testEnv(local))).toEqual([]);
  });

  it("requires SESSION_SECRET of at least 32 bytes", () => {
    expect(problemsOf(testEnv({ SESSION_SECRET: "short" }))).toContain(
      "SESSION_SECRET must be at least 32 bytes",
    );
    expect(problemsOf(testEnv({ SESSION_SECRET: undefined }))).toContain(
      "SESSION_SECRET is required",
    );
  });

  it("never echoes secret values in errors", () => {
    const value = "x".repeat(10);
    const error = (() => {
      try {
        loadAuthConfig(testEnv({ SESSION_SECRET: value, SOS_SERVICE_TOKEN_KEY: value }));
      } catch (caught) {
        return caught as Error;
      }
      return null;
    })();
    expect(error?.message).not.toContain(value);
  });

  it("refuses dev-only placeholder secrets on https deployments", () => {
    const placeholder = `dev-only-${"a".repeat(40)}`;
    expect(problemsOf(testEnv({ SESSION_SECRET: placeholder }))).toContain(
      "SESSION_SECRET still has a dev-only placeholder value",
    );
  });

  it("allows plain http only for loopback hosts, and then turns off Secure cookies", () => {
    const local = loadAuthConfig(testEnv({ APP_BASE_URL: "http://localhost:3000" }));
    expect(local.secureCookies).toBe(false);

    expect(problemsOf(testEnv({ APP_BASE_URL: "http://office.school.example" }))).toContain(
      "APP_BASE_URL must use https (plain http is allowed only for localhost)",
    );
  });

  it("FR-ACC-086: the operator console is this host, or the control plane of a school's own server", () => {
    expect(loadAuthConfig(testEnv()).consoleUrl?.origin).toBe("https://office.school.example");
    const dedicated = { SOS_DEPLOYMENT_MODE: "dedicated" };
    expect(loadAuthConfig(testEnv(dedicated)).consoleUrl).toBeNull();
    const url = "https://app.schoolos.example";
    expect(
      loadAuthConfig(testEnv({ ...dedicated, SOS_CONTROL_PLANE_URL: url })).consoleUrl?.origin,
    ).toBe(url);
    for (const wrong of ["http://app.schoolos.example", "nonsense"]) {
      expect(problemsOf(testEnv({ ...dedicated, SOS_CONTROL_PLANE_URL: wrong }))).toContain(
        "SOS_CONTROL_PLANE_URL must be an https address",
      );
    }
  });

  it("switches the control plane off on dedicated hosts", () => {
    expect(loadAuthConfig(testEnv({ SOS_DEPLOYMENT_MODE: "dedicated" })).platformEnabled).toBe(
      false,
    );
  });
});
