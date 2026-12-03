/**
 * A small stand-in for the API's own sign-in routes, `/api/v1/auth/*` (ADR-0080): accounts,
 * tickets, links and rotating refresh tokens, with the contract's answers. Synthetic people only.
 * Used by the BFF unit tests; the e2e stand-in has its own in e2e/support/auth-api.ts.
 */
import { createHash, randomBytes } from "node:crypto";

export const TEST_PASSWORD = "four synthetic words here";
export const TEST_CODE = "246810";

export interface FakePerson {
  sub: string;
  name?: string;
  /** Whether this sign-in counts as two-step (the tokens say so). */
  mfa?: boolean;
  /** Ask for a code before the tokens. */
  askCode?: boolean;
  /** What comes before the tokens, in order. */
  first?: ("mfa_setup_required" | "password_change_required")[];
}

/** A break-glass hand-over the control plane signed (ADR-0080 decision 11). */
export interface FakeHandover {
  challenge: string;
  request_id: string;
  tenant_id: string;
}

const random = () => randomBytes(12).toString("hex");

function problem(status: number, code: string, extra: object = {}): Response {
  return Response.json(
    { status, code, title: "Refused", ...extra },
    { status, headers: { "content-type": "application/problem+json" } },
  );
}

export function createFakeAuth(now: () => number = Date.now) {
  const people = new Map<string, FakePerson>();
  const tickets = new Map<string, { person: FakePerson; steps: string[] }>();
  const refresh = new Map<string, FakePerson>();
  const access = new Map<string, FakePerson>();
  const links = new Map<string, { person: FakePerson; purpose: string; realm: string }>();
  /** Who finished a sign-in here before: the API lets them through while the address waits. */
  const knownHere = new Set<string>();
  const handovers = new Map<string, FakeHandover>();
  const calls: Request[] = [];
  const revoked: string[] = [];
  /** The next answer of one path, instead of the real one. */
  const scripted = new Map<string, () => Response>();

  function tokens(person: FakePerson) {
    knownHere.add(person.sub);
    const accessToken = `eyJ-access-${random()}`;
    const refreshToken = `rt-${random()}`;
    access.set(accessToken, person);
    refresh.set(refreshToken, person);
    return {
      access_token: accessToken,
      access_expires_at: new Date(now() + 600_000).toISOString(),
      refresh_token: refreshToken,
      subject: person.sub,
      display_name: person.name ?? null,
      auth_time: new Date(now()).toISOString(),
      mfa: person.mfa ?? false,
    };
  }

  function result(person: FakePerson, steps: string[]) {
    const [status, ...rest] = steps;
    if (!status) return { status: "signed_in", tokens: tokens(person), ticket: null };
    const ticket = `ticket-${random()}`;
    tickets.set(ticket, { person, steps: rest });
    return { status, tokens: null, ticket };
  }

  async function answer(request: Request): Promise<Response> {
    const path = new URL(request.url).pathname.replace("/api/v1/auth/", "");
    const script = scripted.get(path);
    if (script) {
      scripted.delete(path);
      return script();
    }
    if (!request.headers.get("x-service-token")) return problem(404, "not_found");
    const sent = (await request.json()) as Record<string, string> & { address_wait_s?: number };
    const { address_wait_s: addressWaitS = 0, ...body } = sent;
    const ticket = tickets.get(body.ticket ?? "");
    const step = (work: (found: NonNullable<typeof ticket>) => Response) =>
      ticket ? work(ticket) : problem(401, "ticket_invalid");
    const spend = () => tickets.delete(body.ticket ?? "");
    switch (path) {
      case "sign-in": {
        if (addressWaitS > 0 && !knownHere.has(body.identifier ?? "")) {
          return problem(429, "too_many_attempts", { retry_after_s: addressWaitS });
        }
        const person = people.get(`${body.realm}:${body.identifier}`);
        if (!person || body.password !== TEST_PASSWORD) return problem(401, "invalid_credentials");
        const steps = [...(person.askCode ? ["mfa_required"] : []), ...(person.first ?? [])];
        return Response.json(result(person, steps));
      }
      case "mfa":
        return step(({ person, steps }) => {
          if (body.code !== TEST_CODE) return problem(401, "invalid_code");
          spend();
          return Response.json(result(person, steps));
        });
      case "mfa/setup":
        return step(() =>
          Response.json({
            secret: "JBSWY3DPEHPK3PXP",
            otpauth_uri: "otpauth://totp/SchoolOS:x?secret=JBSWY3DPEHPK3PXP",
            qr_svg: "<svg xmlns='http://www.w3.org/2000/svg'/>",
          }),
        );
      case "mfa/setup/confirm":
        return step(({ person, steps }) => {
          if (body.code !== TEST_CODE) return problem(401, "invalid_code");
          spend();
          return Response.json({
            recovery_codes: Array.from({ length: 10 }, (_, i) => `code-${i}`),
            next: result({ ...person, mfa: true }, steps),
          });
        });
      case "password/first":
        return step(({ person, steps }) => {
          if ((body.new_password ?? "").length < 12) {
            return problem(422, "password_not_allowed", { reasons: ["too_short"] });
          }
          spend();
          return Response.json(result(person, steps));
        });
      case "password/forgot":
        return Response.json({ status: "accepted", email_enabled: true }, { status: 202 });
      case "links/inspect": {
        const link = links.get(body.token ?? "");
        if (!link) return problem(404, "link_invalid");
        return Response.json({
          purpose: link.purpose,
          realm: link.realm,
          sign_in_name: `${link.person.sub}.sample`,
        });
      }
      case "links/redeem": {
        const link = links.get(body.token ?? "");
        if (!link) return problem(404, "link_invalid");
        if (link.purpose !== "verify_email" && (body.new_password ?? "").length < 12) {
          return problem(422, "password_not_allowed", { reasons: ["too_short"] });
        }
        links.delete(body.token ?? "");
        if (link.purpose === "verify_email") {
          return Response.json({ status: "email_verified", tokens: null, ticket: null });
        }
        return Response.json(result(link.person, link.person.askCode ? ["mfa_required"] : []));
      }
      case "refresh": {
        const person = refresh.get(body.refresh_token ?? "");
        refresh.delete(body.refresh_token ?? "");
        return person ? Response.json(tokens(person)) : problem(401, "session_ended");
      }
      case "revoke":
        revoked.push(body.refresh_token ?? "");
        refresh.delete(body.refresh_token ?? "");
        return new Response(null, { status: 204 });
      case "step-up": {
        const bearer = (request.headers.get("authorization") ?? "").replace("Bearer ", "");
        const person = access.get(bearer);
        if (!person) return problem(401, "unauthenticated");
        if (body.password !== TEST_PASSWORD) return problem(401, "invalid_credentials");
        if (person.askCode && !body.code) return problem(422, "code_required");
        if (person.askCode && body.code !== TEST_CODE) return problem(401, "invalid_code");
        return Response.json(tokens(person));
      }
      case "support/redeem": {
        const found = handovers.get(body.assertion ?? "");
        const challenge = createHash("sha256")
          .update(body.verifier ?? "")
          .digest("base64url");
        if (!found || found.challenge !== challenge) {
          return problem(401, "support_handover_invalid");
        }
        handovers.delete(body.assertion ?? "");
        const { request_id, tenant_id } = found;
        const person = { sub: "op-sub-1", name: "SchoolOS support", mfa: true };
        return Response.json({ ...tokens(person), request_id, tenant_id });
      }
      default:
        return problem(404, "not_found");
    }
  }

  return {
    calls,
    revoked,
    /** Refresh token requests so far. */
    refreshes: () => calls.filter((call) => call.url.endsWith("/auth/refresh")).length,
    addPerson(realm: "staff" | "operator", person: FakePerson): string {
      people.set(`${realm}:${person.sub}`, person);
      return person.sub;
    },
    addLink(purpose: "setup" | "reset" | "verify_email", person: FakePerson, realm = "staff") {
      const token = `link-${random()}`;
      links.set(token, { person, purpose, realm });
      return token;
    },
    addHandover(handover: FakeHandover): string {
      const assertion = `assertion-${random()}`;
      handovers.set(assertion, handover);
      return assertion;
    },
    script(path: string, response: () => Response) {
      scripted.set(path, response);
    },
    problem,
    answer(request: Request): Promise<Response> {
      calls.push(request.clone());
      return answer(request);
    },
  };
}

export type FakeAuth = ReturnType<typeof createFakeAuth>;
