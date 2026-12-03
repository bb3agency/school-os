import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { NAV_WORDS } from "@/components/shell/nav-words";
import { ShellPages, type ReachablePage } from "@/components/shell/shell-pages";
import { schoolNavGroups, type NavTranslate } from "@/components/shell/SchoolShell";
import { messages, renderWithIntl } from "@/test/render";
import { pagesForQuestion } from "./where-to-look";
import { WhereToLook } from "./WhereToLook";

/**
 * FR-FIT-134: the questions people ask in a school office that Ask cannot answer from what it may
 * read (a person's status, a list of names, money by day), and the screen each one belongs to.
 * Synthetic questions only.
 */

const label = (key: string): string =>
  key
    .split(".")
    .reduce<unknown>(
      (node, part) => (node as Record<string, unknown>)[part],
      messages.en,
    ) as string;
const PAGES: ReachablePage[] = schoolNavGroups(label as unknown as NavTranslate)
  .flatMap((group) => group.items)
  .map((item) => ({
    href: item.href,
    label: item.label,
    ...(NAV_WORDS[item.href] ? { words: NAV_WORDS[item.href] as string } : {}),
  }));

describe("where to look when nothing was found", () => {
  it.each([
    ["Who are the fee defaulters of Class 8?", "/fees/dues"],
    ["How much cash was collected yesterday?", "/fees/daily"],
    ["Show the receipt of the cheque that bounced", "/fees/cheques"],
    ["Who has not paid the bus fee?", "/fees/addons"],
    ["Is the TC of the boy who left in June ready?", "/certificates"],
    ["Who is absent today in 6-B?", "/attendance"],
    ["Which teacher has not entered marks?", "/completeness"],
    ["When is the next parent meeting?", "/ptm"],
    ["What is the password of the new teacher?", "/settings/users"],
    ["Which day is the half yearly exam timetable?", "/exam-schedule"],
    ["Was the WhatsApp message delivered to parents?", "/messages"],
    ["Who got the sibling discount?", "/fees/siblings"],
    ["How old is our fire NOC?", "/compliance"],
    ["Whose scholarship is pending?", "/fees/sponsors"],
  ])("%s", (question, expected) => {
    expect(pagesForQuestion(PAGES, question).map((page) => page.href)).toContain(expected);
  });

  it("guesses nothing from a name or from words that say nothing", () => {
    for (const question of ["Synthetica Lakshmi Devi", "What is this?", "How many are there?"]) {
      expect(pagesForQuestion(PAGES, question), question).toEqual([]);
    }
  });

  it("offers links only to pages the person may open, never Ask itself", () => {
    const mine = PAGES.filter((page) => ["/ask", "/certificates"].includes(page.href));
    renderWithIntl(
      <ShellPages.Provider value={mine}>
        <WhereToLook question="Ask: who are the defaulters, and is the TC ready?" />
      </ShellPages.Provider>,
    );
    const region = screen.getByRole("region", { name: messages.en.ask.notFound.look });
    expect(
      within(region)
        .getAllByRole("link")
        .map((link) => link.getAttribute("href")),
    ).toEqual(["/certificates"]);
  });
});
