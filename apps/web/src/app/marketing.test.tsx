import { screen, within } from "@testing-library/react";
import { NextIntlClientProvider } from "next-intl";
import type * as Navigation from "next/navigation";
import userEvent from "@testing-library/user-event";
import type { ReactElement } from "react";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  DAY_STORIES,
  FEATURE_SECTIONS,
  FEATURE_STATUS,
  RECORD_FEATURES,
  ROLES,
  ROLE_FEATURES,
} from "@/features/marketing/links";
import { readMarketingSettings } from "@/features/marketing/settings";
import { intlErrors, messages, renderWithIntl } from "@/test/render";

let pathname = "/welcome";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => pathname,
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

import AboutPage from "./[locale]/about/page";
import FeaturesPage from "./[locale]/features/page";
import PricingPage from "./[locale]/pricing/page";
import SecurityPage from "./[locale]/security/page";
import SignedOutPage from "./[locale]/signed-out/page";
import WelcomePage from "./[locale]/welcome/page";
import { duplicateLandmarks } from "@/test/landmarks";

/**
 * Public marketing pages (FR-IAM-001 public entry, NFR-A11Y-001, NFR-I18N-001, SEC-010):
 * home, features, security, pricing and about render without a session, with one h1,
 * landmarks and the right calls to action; contact details only when configured; 404 on a
 * dedicated host; CSP-safe (no style attributes, no external resources) and honest (no prices,
 * ratings, testimonials or counts).
 */

const m = messages.en.marketing;
const PAGES = {
  welcome: { Page: WelcomePage, h1: `${m.home.headlineLead} ${m.home.headlineAccent}` },
  features: { Page: FeaturesPage, h1: m.features.headline },
  security: { Page: SecurityPage, h1: m.security.headline },
  pricing: { Page: PricingPage, h1: m.pricing.headline },
  about: { Page: AboutPage, h1: m.about.headline },
} as const;
type PageName = keyof typeof PAGES;
const NAMES = Object.keys(PAGES) as PageName[];

/**
 * The href exactly as rendered. No URL carries a locale (ADR-0036 note, 2026-09-30), so the
 * links are compared as they are: a `/en` or `/te` prefix fails the comparison.
 */
const bare = (href: string | null) => href ?? "";

function render(name: PageName) {
  pathname = `/${name}`;
  const { Page } = PAGES[name];
  return renderWithIntl(Page() as ReactElement);
}

const CONTACT = {
  SOS_PUBLIC_CONTACT_EMAIL: "hello@schoolos.example",
  SOS_PUBLIC_COMPANY_NAME: "Sample Company Private Limited",
  SOS_PUBLIC_COMPANY_ADDRESS: "1 Sample Road|Vijayawada 520001",
};
function withContact() {
  for (const [key, value] of Object.entries(CONTACT)) vi.stubEnv(key, value);
}

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("marketing pages render with structure and calls to action (FR-IAM-001)", () => {
  for (const name of NAMES) {
    it(`${name}: one h1, landmarks, skip link first, header links to every page`, () => {
      const { container } = render(name);
      expect(intlErrors).toEqual([]);
      const h1 = screen.getAllByRole("heading", { level: 1 });
      expect(h1).toHaveLength(1);
      expect(h1[0]).toHaveTextContent(PAGES[name].h1);
      const first = container.querySelector("a");
      expect(first).toHaveTextContent(messages.en.common.skipToContent);
      expect(first).toHaveAttribute("href", "#main");
      expect(screen.getByRole("main")).toHaveAttribute("id", "main");
      const banner = screen.getByRole("banner");
      expect(screen.getByRole("contentinfo")).toBeInTheDocument();
      const nav = within(banner).getByRole("navigation", { name: m.nav.label });
      expect(
        within(nav)
          .getAllByRole("link")
          .map((a) => bare(a.getAttribute("href"))),
      ).toEqual(["/features", "/security", "/pricing", "/about"]);
      // The current page is marked (never the others).
      const current = container.querySelectorAll('[aria-current="page"]');
      expect(current).toHaveLength(1);
      expect(bare(current[0]!.getAttribute("href"))).toBe(
        name === "welcome" ? "/welcome" : `/${name}`,
      );
      // "Sign in" for existing schools goes to the staff sign-in.
      for (const link of screen.getAllByRole("link", { name: m.cta.signIn })) {
        expect(link).toHaveAttribute("href", "/bff/auth/login");
      }
      // Heading levels never skip (h1 → h2 → h3).
      const levels = [...container.querySelectorAll("h1, h2, h3, h4")].map((h) =>
        Number(h.tagName[1]),
      );
      levels.forEach((level, index) => {
        if (index > 0)
          expect(level - levels[index - 1]!, `${name} heading ${index}`).toBeLessThanOrEqual(1);
      });
    });

    it(`${name}: without contact settings there is no "Talk to us", no email and no company`, () => {
      const { container } = render(name);
      expect(screen.queryByRole("link", { name: new RegExp(m.cta.talk) })).toBeNull();
      expect(container.querySelector('a[href^="mailto:"]')).toBeNull();
      expect(container.textContent).not.toMatch(/@|©/);
    });

    it(`${name}: with contact settings "Talk to us" is a mailto link`, () => {
      withContact();
      const { container } = render(name);
      const talk = screen.getAllByRole("link", { name: new RegExp(`^${m.cta.talk}`) });
      expect(talk.length).toBeGreaterThan(0);
      for (const link of talk) {
        expect(link).toHaveAttribute("href", `mailto:${CONTACT.SOS_PUBLIC_CONTACT_EMAIL}`);
      }
      expect(container.textContent).toContain(CONTACT.SOS_PUBLIC_COMPANY_NAME);
    });

    it(`${name}: CSP-safe and self-contained (SEC-010)`, () => {
      withContact();
      const { container } = render(name);
      expect(container.querySelectorAll("[style]")).toHaveLength(0);
      expect(container.querySelectorAll("script, iframe, link, video, object")).toHaveLength(0);
      // The only images are the line illustrations from 'self' (docs/17 §5.6), decorative
      // unless they carry an alt text.
      for (const img of container.querySelectorAll("img")) {
        expect(img.getAttribute("src") ?? "").toMatch(/^\/illustrations\/[a-z-]+\.svg$/);
        expect(img.hasAttribute("alt")).toBe(true);
      }
      for (const link of container.querySelectorAll("a")) {
        expect(link.getAttribute("href") ?? "").toMatch(/^(#|\/(?!\/)|mailto:)/);
      }
      // Illustrations are decorative with a text caption, never interactive.
      for (const figure of container.querySelectorAll("figure")) {
        expect(figure.querySelector("figcaption")?.textContent?.trim()).not.toBe("");
        expect(
          figure.querySelector('[aria-hidden="true"] a, [aria-hidden="true"] button'),
        ).toBeNull();
      }
    });

    it(`${name}: the server HTML has no style attribute, so the nonce CSP blocks nothing`, () => {
      withContact();
      const { Page } = PAGES[name];
      const html = renderToString(
        <NextIntlClientProvider locale="en" messages={messages.englishOnly} timeZone="Asia/Kolkata">
          {Page() as ReactElement}
        </NextIntlClientProvider>,
      );
      expect(html).not.toMatch(/\sstyle="/);
      expect(html).toContain('id="main"');
    });
  }

  it("the home page shows the four sources, how it works, the plans and a closed FAQ", () => {
    const { container } = render("welcome");
    const sources = screen.getByRole("region", { name: m.home.sourcesLabel });
    for (const source of Object.values(m.home.sources)) {
      expect(within(sources).getByText(source)).toBeInTheDocument();
    }
    const h2 = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(h2).toEqual(
      expect.arrayContaining([
        m.home.how.title,
        m.home.highlights.title,
        m.home.security.title,
        m.home.plans.title,
        m.home.faq.title,
        m.home.closing.title,
      ]),
    );
    const details = [...container.querySelectorAll("details")];
    expect(details).toHaveLength(5);
    for (const item of details) {
      expect(item.firstElementChild?.tagName).toBe("SUMMARY");
      expect(item).not.toHaveAttribute("open");
    }
    // Every feature links to its section on /features: the school day first, by the clock, then
    // the records underneath. Together they are every section, each once (FR-UI-057).
    const tiles = within(
      screen.getByRole("region", { name: m.home.highlights.title }),
    ).getAllByRole("link");
    expect(tiles.map((a) => bare(a.getAttribute("href")))).toEqual([
      "/features#attendance",
      "/features#fees",
      "/features#corrections",
      "/features#ask",
      "/features#messages",
      "/features#brief",
      "/features#records",
      "/features#checks",
      "/features#certificates",
      "/features#audit",
    ]);
    expect([...DAY_STORIES, ...RECORD_FEATURES].sort()).toEqual([...FEATURE_SECTIONS].sort());
    // Without a contact address, "See how it works" leads to the steps.
    expect(screen.getByRole("link", { name: m.home.secondary })).toHaveAttribute("href", "#how");
    expect(container.querySelector("section#how")).not.toBeNull();
  });

  it("the hero shows the wrong spelling caught, as sample data described for screen readers (FR-UI-055)", () => {
    const { container } = render("welcome");
    const figure = container.querySelector("figure");
    expect(figure?.querySelector("figcaption")).toHaveTextContent(m.mock.hero);
    const picture = figure?.querySelector('[aria-hidden="true"]');
    expect(picture).toHaveTextContent(m.sample);
    expect(picture).toHaveTextContent("LAXMI");
    expect(picture).toHaveTextContent("K. Lakshmi Prasanna");
    expect(picture).toHaveTextContent(m.mock.book.differs);
    expect(picture).toHaveTextContent(m.mock.book.approved);
    // It plays from the server markup (CSS only); every other scene waits for the reader.
    expect(picture?.querySelector('[data-play="load"]')).not.toBeNull();
    expect(container.querySelectorAll("[data-scene][data-play]")).toHaveLength(0);
  });

  it("every product picture on every page is labelled as sample data (FR-UI-056)", () => {
    for (const name of NAMES) {
      const { container, unmount } = render(name);
      for (const picture of container.querySelectorAll('figure > [aria-hidden="true"]')) {
        expect(picture.textContent, name).toContain(m.sample);
      }
      unmount();
    }
  });

  it("each reader has their own way in: a role, its job and links to the sections (FR-UI-059)", () => {
    render("welcome");
    const roles = screen.getByRole("region", { name: m.home.roles.title });
    expect(ROLES).toEqual(["owner", "principal", "office", "accountant", "teacher"]);
    for (const role of ROLES) {
      const term = within(roles).getByText(m.home.roles[role].name);
      const entry = term.parentElement as HTMLElement;
      expect(entry).toHaveTextContent(m.home.roles[role].body);
      expect(
        within(entry)
          .getAllByRole("link")
          .map((a) => bare(a.getAttribute("href"))),
      ).toEqual(ROLE_FEATURES[role].map((feature) => `/features#${feature}`));
    }
  });

  it("who can open a child's record is a real table on home and security (FR-UI-060)", () => {
    for (const name of ["welcome", "security"] as const) {
      const { unmount } = render(name);
      const table = screen.getByRole("table", { name: m.home.security.accessTitle });
      for (const { who, answer } of Object.values(m.home.security.access)) {
        const row = within(table).getByRole("rowheader", { name: who }).closest("tr");
        expect(row, who).toHaveTextContent(answer);
      }
      // SchoolOS staff: never without the school, and the one exception is said here too.
      expect(table).toHaveTextContent(/Only with your school's approval, except in .* emergency/);
      unmount();
    }
  });

  it("a feature shows the Planned badge exactly when FEATURE_STATUS says so (FR-MKT-001)", () => {
    for (const feature of FEATURE_SECTIONS) {
      const planned = FEATURE_STATUS[feature].status === "planned";
      const home = render("welcome");
      const tile = within(screen.getByRole("region", { name: m.home.highlights.title }))
        .getAllByText(m.home.highlights[feature].title)[0]!
        .closest("li");
      expect(tile?.textContent?.includes(m.planned), feature).toBe(planned);
      home.unmount();
      const page = render("features");
      const section = within(page.container).getByRole("region", {
        name: m.features[feature].title,
      });
      expect(section.textContent?.includes(m.planned), feature).toBe(planned);
      page.unmount();
    }
  });

  it("certificates are built (docs/14 M3) and carry no Planned badge (FR-MKT-002)", () => {
    expect(FEATURE_STATUS.certificates.status).toBe("available");
    const { container } = render("features");
    expect(container.querySelector("section#certificates")?.textContent).not.toContain(m.planned);
  });

  it("features: one anchored section per feature, with a jump list", () => {
    const { container } = render("features");
    const jump = screen.getByRole("navigation", { name: m.features.jumpLabel });
    const ids = within(jump)
      .getAllByRole("link")
      .map((a) => a.getAttribute("href"));
    expect(ids).toEqual(FEATURE_SECTIONS.map((feature) => `#${feature}`));
    expect(ids).toEqual([
      "#records",
      "#checks",
      "#corrections",
      "#certificates",
      "#attendance",
      "#fees",
      "#messages",
      "#ask",
      "#brief",
      "#audit",
    ]);
    for (const id of ids) {
      expect(container.querySelector(`section${id ?? ""}`), id ?? "").not.toBeNull();
    }
  });

  it("pricing: two plans with ADR-0038's starting prices before GST, and a comparison table", async () => {
    render("pricing");
    expect(
      screen.getByRole("heading", { level: 2, name: m.pricing.shared.name }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { level: 2, name: m.pricing.dedicated.name }),
    ).toBeInTheDocument();
    // The numbers come from catalogue.ts (pinned to billing.yaml by catalogue.test.ts).
    const shared = screen.getByRole("article", { name: m.pricing.shared.name });
    expect(shared).toHaveTextContent("₹4,999 a month");
    expect(shared).toHaveTextContent("plus ₹15,000 once, for implementation and data verification");
    expect(shared).toHaveTextContent(m.pricing.price.label);
    const dedicated = screen.getByRole("article", { name: m.pricing.dedicated.name });
    expect(dedicated).toHaveTextContent("₹9,900 a month");
    expect(dedicated).toHaveTextContent("plus ₹49,000 once");
    const table = screen.getByRole("table", { name: m.pricing.compare.caption });
    expect(within(table).getAllByRole("row")).toHaveLength(9);
    // The table compares the prices too, from the same catalogue.
    const row = (name: string) =>
      within(table).getByRole("rowheader", { name }).closest("tr") as HTMLElement;
    expect(row(m.pricing.compare.monthly)).toHaveTextContent(/₹4,999.*₹9,900/);
    expect(row(m.pricing.compare.once)).toHaveTextContent(/₹15,000.*₹49,000/);
    expect(within(table).getByText(m.pricing.compare.domainDedicated)).toBeInTheDocument();
    // WA-03 (axe landmark-unique): no two landmarks share a role and a name.
    expect(await duplicateLandmarks()).toEqual([]);
  });

  it("pricing explains the packaging: fee basis, what everyone gets, the one-time fee, AI, GST, next steps", () => {
    render("pricing");
    const region = (name: string) => screen.getByRole("region", { name });

    // What a school pays for: the plan, the one-time fee, the AI bundle and GST.
    const basis = region(m.pricing.basis.title);
    expect(basis).toHaveTextContent("GST at 18% is added to every price on this page");
    for (const factor of ["tier", "oneTime", "ai", "gst"] as const) {
      expect(
        within(basis).getByRole("heading", { level: 3, name: m.pricing.basis[factor].title }),
      ).toBeInTheDocument();
    }

    // What every school gets.
    const everyone = region(m.pricing.everyone.title);
    for (const item of Object.values(m.pricing.everyone.items)) {
      expect(within(everyone).getByText(item)).toBeInTheDocument();
    }

    // The one-time implementation and data verification fee and what it covers.
    const implementation = region(m.pricing.implementation.title);
    const covers = within(implementation).getByRole("list", {
      name: m.pricing.implementation.coversLabel,
    });
    expect(within(covers).getAllByRole("listitem")).toHaveLength(7);
    expect(implementation).toHaveTextContent("₹15,000 on Shared and ₹49,000 on Dedicated");
    for (const item of Object.values(m.pricing.implementation.items)) {
      expect(within(covers).getByText(item)).toBeInTheDocument();
    }

    // AI answer bundles: quota and monthly price each, and the price of an extra answer.
    const ai = region(m.pricing.ai.title);
    for (const bundle of ["lite", "standard", "high", "extra"] as const) {
      expect(
        within(ai).getByRole("heading", { level: 3, name: m.pricing.ai[bundle].name }),
      ).toBeInTheDocument();
    }
    const card = (name: string) =>
      within(ai).getByRole("heading", { level: 3, name }).closest("li") as HTMLElement;
    expect(card("Lite")).toHaveTextContent("₹699 a month");
    expect(card("Lite")).toHaveTextContent("300 answers a month");
    expect(card("Standard")).toHaveTextContent("₹1,499 a month");
    expect(card("Standard")).toHaveTextContent("1,000 answers a month");
    expect(card("High")).toHaveTextContent("₹3,499 a month");
    expect(card("High")).toHaveTextContent("3,000 answers a month");
    expect(card(m.pricing.ai.extra.name)).toHaveTextContent("cost ₹1.50 each");

    // Billing cycle, GST shown separately and what SchoolOS never charges for.
    const billing = region(m.pricing.billing.title);
    expect(within(billing).getByText(m.pricing.billing.cycle)).toBeInTheDocument();
    expect(
      within(billing).getByText(
        "GST at 18% (CGST and SGST, or IGST) is added on every tax invoice, never hidden inside a price.",
      ),
    ).toBeInTheDocument();
    expect(within(billing).getByText(m.pricing.billing.extras)).toBeInTheDocument();

    // docs/18 R4: the quote always states migration, training and GST.
    expect(m.pricing.next.steps.quote.body).toMatch(/migrating/);
    expect(m.pricing.next.steps.quote.body).toMatch(/training/);
    expect(m.pricing.next.steps.quote.body).toMatch(/GST/);

    // What happens after you contact us: numbered steps in order.
    const next = region(m.pricing.next.title);
    const steps = within(next).getByRole("list");
    expect(steps.tagName).toBe("OL");
    expect(
      within(steps)
        .getAllByRole("heading", { level: 3 })
        .map((h) => h.textContent),
    ).toEqual([
      m.pricing.next.steps.reply.title,
      m.pricing.next.steps.demo.title,
      m.pricing.next.steps.quote.title,
      m.pricing.next.steps.start.title,
    ]);
  });

  it("pricing works out the first invoice for the chosen plan and bundle (FR-UI-062)", async () => {
    render("pricing");
    const basis = screen.getByRole("region", { name: m.pricing.basis.title });
    const amount = (label: string) =>
      within(basis).getByText(label, { selector: "dt" }).parentElement as HTMLElement;
    // Shared, no AI bundle: (4,999 + 15,000) + 18%.
    expect(within(basis).getByRole("radio", { name: m.pricing.shared.name })).toBeChecked();
    expect(amount(m.pricing.quote.first)).toHaveTextContent("₹23,598.82");
    expect(amount(m.pricing.quote.later)).toHaveTextContent("₹5,898.82");
    await userEvent.click(within(basis).getByRole("radio", { name: m.pricing.dedicated.name }));
    await userEvent.click(within(basis).getByRole("radio", { name: m.pricing.ai.lite.name }));
    // (9,900 + 699 + 49,000) + 18%, then (9,900 + 699) + 18%.
    expect(amount(m.pricing.quote.first)).toHaveTextContent("₹70,326.82");
    expect(amount(m.pricing.quote.later)).toHaveTextContent("₹12,506.82");
    expect(basis).toHaveTextContent(m.pricing.quote.note);
  });

  it("pricing describes Dedicated as a managed, isolated environment, never 'your own server'", () => {
    render("pricing");
    const dedicated = screen.getByRole("article", { name: m.pricing.dedicated.name });
    expect(dedicated).toHaveTextContent(
      "A managed, isolated SchoolOS environment with your own domain, a dedicated database and a documented data export",
    );
    const text = JSON.stringify(m);
    expect(text).not.toMatch(/own server|your server|source code|own the (code|software)/i);
  });

  it("about: the contact block appears only with settings, and shows each set line", () => {
    render("about");
    expect(screen.queryByRole("heading", { name: m.about.contact.title })).toBeNull();
    withContact();
    render("about");
    const contact = screen.getByRole("region", { name: m.about.contact.title });
    expect(contact).toHaveTextContent(CONTACT.SOS_PUBLIC_COMPANY_NAME);
    expect(within(contact).getByText("1 Sample Road")).toBeInTheDocument();
    expect(within(contact).getByText("Vijayawada 520001")).toBeInTheDocument();
    expect(
      within(contact).getByRole("link", { name: CONTACT.SOS_PUBLIC_CONTACT_EMAIL }),
    ).toHaveAttribute("href", `mailto:${CONTACT.SOS_PUBLIC_CONTACT_EMAIL}`);
  });

  it("with Telugu off: English only, no language switch (ADR-0036)", () => {
    for (const name of NAMES) {
      const { container, unmount } = render(name);
      expect(container.textContent ?? "", name).not.toMatch(/[ఀ-౿]|Telugu/);
      expect(screen.queryByRole("navigation", { name: messages.en.language.label })).toBeNull();
      unmount();
    }
  });
});

describe("dedicated host: no marketing, a plain sign-in (docs/17 §5.6)", () => {
  it.each(["features", "security", "pricing", "about"] as const)("/%s answers 404", (name) => {
    vi.stubEnv("SOS_DEPLOYMENT_MODE", "dedicated");
    withContact();
    expect(() => PAGES[name].Page()).toThrow(/NEXT_HTTP_ERROR_FALLBACK;404/);
  });

  it("the mode is read with surrounding spaces trimmed", () => {
    vi.stubEnv("SOS_DEPLOYMENT_MODE", " dedicated ");
    expect(() => PAGES.pricing.Page()).toThrow(/NEXT_HTTP_ERROR_FALLBACK;404/);
    vi.stubEnv("SOS_DEPLOYMENT_MODE", "shared");
    expect(() => PAGES.pricing.Page()).not.toThrow();
  });

  it("/welcome is a branded sign-in page with no marketing links or contact", () => {
    vi.stubEnv("SOS_DEPLOYMENT_MODE", "dedicated");
    withContact();
    const { container } = render("welcome");
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(m.dedicated.headline);
    const links = screen.getAllByRole("link");
    expect(links.map((a) => a.getAttribute("href"))).toEqual(["/bff/auth/login"]);
    expect(container.textContent).not.toContain(CONTACT.SOS_PUBLIC_CONTACT_EMAIL);
    expect(container.querySelectorAll("[style]")).toHaveLength(0);
  });
});

describe("marketing settings (SOS_PUBLIC_*)", () => {
  it("unset or blank values show nothing", () => {
    expect(readMarketingSettings({})).toEqual({
      contactEmail: null,
      companyName: null,
      companyAddress: null,
      whatsappNumber: null,
    });
    expect(
      readMarketingSettings({
        SOS_PUBLIC_CONTACT_EMAIL: "  ",
        SOS_PUBLIC_COMPANY_NAME: " ",
        SOS_PUBLIC_COMPANY_ADDRESS: "|",
        SOS_PUBLIC_WHATSAPP_NUMBER: " ",
      }),
    ).toEqual({
      contactEmail: null,
      companyName: null,
      companyAddress: null,
      whatsappNumber: null,
    });
  });

  it("an address that could break out of the mailto link is refused", () => {
    for (const bad of [
      "not-an-email",
      "a@b",
      "x@y.com?subject=hi",
      "a b@c.com",
      "a@b.com,c@d.com",
      "javascript:alert(1)@x.com",
    ]) {
      expect(readMarketingSettings({ SOS_PUBLIC_CONTACT_EMAIL: bad }).contactEmail, bad).toBeNull();
    }
    expect(
      readMarketingSettings({ SOS_PUBLIC_CONTACT_EMAIL: " hello@schoolos.example " }).contactEmail,
    ).toBe("hello@schoolos.example");
  });

  it("a name or address longer than 200 characters is ignored, not cut", () => {
    const long = "A".repeat(201);
    expect(readMarketingSettings({ SOS_PUBLIC_COMPANY_NAME: long }).companyName).toBeNull();
    expect(readMarketingSettings({ SOS_PUBLIC_COMPANY_ADDRESS: long }).companyAddress).toBeNull();
    expect(readMarketingSettings({ SOS_PUBLIC_COMPANY_NAME: "A".repeat(200) }).companyName).toBe(
      "A".repeat(200),
    );
  });

  it("invalid settings render the pages without the parts they would fill", () => {
    vi.stubEnv("SOS_PUBLIC_CONTACT_EMAIL", "x@y.com?subject=hi");
    vi.stubEnv("SOS_PUBLIC_COMPANY_NAME", "A".repeat(201));
    for (const name of NAMES) {
      const { container, unmount } = render(name);
      expect(container.querySelector('a[href^="mailto:"]'), name).toBeNull();
      expect(container.textContent, name).not.toMatch(/©|AAAA/);
      unmount();
    }
  });

  it("the address splits into lines on | or \\n", () => {
    expect(
      readMarketingSettings({ SOS_PUBLIC_COMPANY_ADDRESS: "Line 1\\nLine 2| Line 3 " })
        .companyAddress,
    ).toEqual(["Line 1", "Line 2", "Line 3"]);
  });
});

describe("WhatsApp call to action (SOS_PUBLIC_WHATSAPP_NUMBER, docs/17 §5.6)", () => {
  // A synthetic number: never a real person's.
  const NUMBER = "+919000000000";
  const DIGITS = "919000000000";
  const MESSAGE = "Hello, I'd like to see SchoolOS for our school.";
  const HREF = `https://wa.me/${DIGITS}?text=${encodeURIComponent(MESSAGE)}`;
  const whatsappLinks = (container: HTMLElement) =>
    [...container.querySelectorAll<HTMLAnchorElement>("a")].filter((a) =>
      (a.getAttribute("href") ?? "").startsWith("https://wa.me/"),
    );

  it("accepts only an international number of digits with an optional leading +", () => {
    expect(readMarketingSettings({ SOS_PUBLIC_WHATSAPP_NUMBER: NUMBER }).whatsappNumber).toBe(
      DIGITS,
    );
    expect(
      readMarketingSettings({ SOS_PUBLIC_WHATSAPP_NUMBER: ` ${DIGITS} ` }).whatsappNumber,
    ).toBe(DIGITS);
    for (const bad of [
      "not-a-number",
      "+91 90000 00000",
      "+91-9000000000",
      "(91) 9000000000",
      "++919000000000",
      "0919000000000",
      "+1234567",
      "+1234567890123456",
      "919000000000?text=hi",
      "919000000000/extra",
      "javascript:alert(1)",
      "+٩١٩٠٠٠٠٠٠٠٠",
    ]) {
      expect(
        readMarketingSettings({ SOS_PUBLIC_WHATSAPP_NUMBER: bad }).whatsappNumber,
        bad,
      ).toBeNull();
    }
  });

  it("the prefilled message is the agreed text and names no student", () => {
    expect(m.cta.whatsappMessage).toBe(MESSAGE);
  });

  it("the link is built from the digits and the URL-encoded message", () => {
    expect(HREF).toBe(
      "https://wa.me/919000000000?text=Hello%2C%20I'd%20like%20to%20see%20SchoolOS%20for%20our%20school.",
    );
  });

  for (const name of NAMES) {
    it(`${name}: hidden when the number is unset or invalid`, () => {
      withContact();
      const { container, unmount } = render(name);
      expect(whatsappLinks(container)).toHaveLength(0);
      expect(container.textContent).not.toContain(m.cta.whatsapp);
      unmount();
      vi.stubEnv("SOS_PUBLIC_WHATSAPP_NUMBER", "+91 90000 00000");
      const second = render(name);
      expect(whatsappLinks(second.container)).toHaveLength(0);
    });

    it(`${name}: when set, "Ask on WhatsApp" is a plain wa.me link with the encoded message`, () => {
      withContact();
      vi.stubEnv("SOS_PUBLIC_WHATSAPP_NUMBER", NUMBER);
      const { container } = render(name);
      const links = whatsappLinks(container);
      expect(links.length).toBeGreaterThan(0);
      for (const link of links) {
        expect(link).toHaveAttribute("href", HREF);
        expect(link).toHaveAttribute("rel", "noopener noreferrer");
        // The name starts with the visible label and says it opens WhatsApp (WCAG 2.5.3).
        expect(link.textContent).toMatch(new RegExp(`^${m.cta.whatsapp}`));
        expect(link.textContent).toContain(m.cta.whatsappOpens);
      }
      // The header carries it too.
      expect(whatsappLinks(screen.getByRole("banner")).length).toBeGreaterThan(0);
      // Still CSP-safe: wa.me is the only address outside the site.
      for (const link of container.querySelectorAll("a")) {
        expect(link.getAttribute("href") ?? "").toMatch(
          /^(#|\/(?!\/)|mailto:|https:\/\/wa\.me\/\d+\?text=)/,
        );
      }
      expect(container.querySelectorAll("[style]")).toHaveLength(0);
    });
  }

  it("sits beside 'Talk to us' in the hero and the closing band, and on each plan", () => {
    withContact();
    vi.stubEnv("SOS_PUBLIC_WHATSAPP_NUMBER", NUMBER);
    const home = render("welcome");
    const hero = screen.getByRole("heading", { level: 1 }).closest("section");
    expect(whatsappLinks(hero as HTMLElement)).toHaveLength(1);
    const closing = screen.getByRole("heading", { level: 2, name: m.home.closing.title });
    expect(whatsappLinks(closing.closest("section") as HTMLElement)).toHaveLength(1);
    home.unmount();
    render("pricing");
    for (const plan of ["shared", "dedicated"] as const) {
      const card = screen.getByRole("article", { name: m.pricing[plan].name });
      expect(whatsappLinks(card), plan).toHaveLength(1);
    }
  });

  it("shows even without an email address, and never on the dedicated sign-in page", () => {
    vi.stubEnv("SOS_PUBLIC_WHATSAPP_NUMBER", NUMBER);
    const { container, unmount } = render("welcome");
    expect(whatsappLinks(container).length).toBeGreaterThan(0);
    unmount();
    vi.stubEnv("SOS_DEPLOYMENT_MODE", "dedicated");
    const dedicated = render("welcome");
    expect(whatsappLinks(dedicated.container)).toHaveLength(0);
  });
});

describe("honest claims (docs/01, 07, 08, 14, 16)", () => {
  it("the marketing copy has no typed-in prices, ratings, testimonials, customer counts or certifications", () => {
    // Prices appear only on /pricing, from catalogue.ts (pinned to billing.yaml by
    // catalogue.test.ts); never typed into the messages, so they cannot drift.
    const text = JSON.stringify(messages.en.marketing);
    expect(text).not.toMatch(/₹|\bRs\.?\s|\bINR\b|\$\d|\bper (month|year)\b|\/(mo|month|yr)\b|%/i);
    expect(text).not.toMatch(/\b\d[\d,]*(\.\d+)? (a month|answers|once)\b/i);
    expect(text).not.toMatch(/★|\brating|testimonial|trusted by|customers? (love|say)|\bloved\b/i);
    expect(text).not.toMatch(/\b\d[\d,]*\+? (schools|students|users|teachers|customers)\b/i);
    expect(text).not.toMatch(/\bISO ?27001|SOC ?2|certified|HIPAA|GDPR compliant/i);
    // AI is sold as question bundles described in words: never "unlimited", never tokens.
    expect(text).not.toMatch(/unlimited|\btokens?\b/i);
    expect(text).not.toMatch(/Telugu/);
  });

  it("claims nothing that waits on an owner decision or is not built (FR-MKT-004)", () => {
    const text = JSON.stringify(messages.en.marketing);
    // RTE register, transport records and report cards on a parent link wait on the owner;
    // register-photo reading has no provider yet (FA-01, D2).
    expect(text).not.toMatch(/RTE|right to education|transport|bus route/i);
    expect(text).not.toMatch(/report cards?|parent link|progress card/i);
    expect(text).not.toMatch(/photograph|OCR|scan(ned)? register/i);
    // No status words outside FEATURE_STATUS, and no hype.
    expect(text).not.toMatch(/coming soon|being prepared|in development|beta/i);
    expect(text).not.toMatch(
      /everything (the|your|you)|all-in-one|revolution|seamless|effortless|best-in-class/i,
    );
    // AI processing location is not promised beyond the regional endpoint (docs/08 §2 open item).
    expect(text).not.toMatch(/processed in India/i);
  });
});

describe("the signed-out page links to the public home page", () => {
  it("keeps its SchoolOS home link", async () => {
    pathname = "/signed-out";
    renderWithIntl(await SignedOutPage({ searchParams: Promise.resolve({}) }));
    expect(screen.getByRole("link", { name: messages.en.auth.signedOut.signIn })).toHaveAttribute(
      "href",
      "/bff/auth/login",
    );
    expect(
      bare(
        screen
          .getByRole("link", { name: messages.en.auth.signedOut.homeLink })
          .getAttribute("href"),
      ),
    ).toBe("/welcome");
  });
});
