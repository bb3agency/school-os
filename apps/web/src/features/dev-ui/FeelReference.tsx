"use client";

import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { Eyebrow } from "@/components/ui/Eyebrow";
import { IconTile, type IconTileTone } from "@/components/ui/IconTile";
import { LoadingState } from "@/components/ui/LoadingState";
import { Milestone } from "@/components/ui/Milestone";
import { KpiCard } from "@/components/ui/StatCard";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";

/*
 * The shared feel (docs/17 §3.6, §5.5) to try by hand, with worst-case synthetic content: press a
 * button, then do the same from the keyboard (only the new row moves).
 */

const LONG =
  "Report cards of Class XII · Bi.P.C. (Biology, Physics, Chemistry) · Section Sunflower approved";
const TONES: readonly IconTileTone[] = ["neutral", "accent", "success", "warning", "danger"];

export function FeelReference() {
  const [plays, setPlays] = useState(1);
  const [rows, setRows] = useState([1, 2]);
  return (
    <div className="space-y-4">
      <Eyebrow>Milestone: long title, crores, nothing but a title</Eyebrow>
      <Milestone
        key={plays}
        celebrate
        title={LONG}
        actions={
          <Button size="sm" variant="secondary" onClick={() => setPlays((n) => n + 1)}>
            Play again
          </Button>
        }
      >
        <span className="num">₹99,99,99,999.00</span> from 5,000 receipts, closed by Venkata Naga
        Sai Lakshmi Narasimha Varaprasad Chowdary Bhimavarapu.
      </Milestone>
      <Milestone title="This day is closed" />

      <Eyebrow>IconTile</Eyebrow>
      <div className="flex flex-wrap gap-3">
        {TONES.map((tone) => (
          <span key={tone} className="inline-flex items-center gap-2 text-sm text-ink">
            <IconTile icon="clipboard" tone={tone} />
            <IconTile icon="clipboard" tone={tone} size="sm" />
            {tone}
          </span>
        ))}
      </div>

      <Eyebrow>Card link: the whole card opens the list behind the number</Eyebrow>
      <div className="grid gap-3 sm:grid-cols-2">
        <KpiCard
          className="card-link"
          href="/findings"
          label="Students with blocking problems in every class and section of the school"
          value="₹99,99,99,999.00"
          unavailableLabel="Not available"
          comparison="From the latest checks"
          aside={<IconTile icon="users" tone="danger" size="sm" />}
        />
        <KpiCard
          className="card-link"
          href="/findings"
          label="Nothing loaded"
          value={null}
          unavailableLabel="Not available"
          aside={<IconTile icon="users" size="sm" />}
        />
      </div>

      <Eyebrow>Rows that arrive, and an edge with more behind it</Eyebrow>
      <Button
        size="sm"
        variant="secondary"
        onClick={() => setRows((all) => [(all[0] ?? 0) + 1, ...all])}
      >
        Add a row
      </Button>
      <TableScroll label="Sample rows" framed className="max-w-md">
        <Table>
          <THead>
            <Tr>
              <Th>Entry</Th>
              <Th>Student</Th>
              <Th numeric>Amount</Th>
            </Tr>
          </THead>
          <TBody>
            {rows.map((row) => (
              <Tr key={row}>
                <Td className="whitespace-nowrap">Entry {row}</Td>
                <Td className="whitespace-nowrap">
                  Venkata Naga Sai Lakshmi Narasimha Varaprasad Chowdary
                </Td>
                <Td numeric>₹1,23,45,678.00</Td>
              </Tr>
            ))}
          </TBody>
        </Table>
      </TableScroll>

      <Eyebrow>Placeholders: table, text</Eyebrow>
      <LoadingState label="Loading…" variant="table" rows={3} />
      <LoadingState label="Loading…" variant="text" rows={2} />
    </div>
  );
}
