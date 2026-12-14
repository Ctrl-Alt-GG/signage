import { useContext } from "react";

import type { LiveSchedulePass, PassLang, ScheduleEntryView } from "../api/client";
import { UI, joined, pick, uiMore } from "../lib/i18n";
import { CompactSlide } from "../lib/stage";
import { Card, EmptyState, Footer, SectionLabel, Title, typeAccent } from "./common";

// What fits in one column: two entries, or one and the count of the others, as on the
// servers and streams slides.
const MAX_ENTRIES = 2;

function visible(entries: ScheduleEntryView[]): ScheduleEntryView[] {
  return entries.length > MAX_ENTRIES ? entries.slice(0, MAX_ENTRIES - 1) : entries;
}

/** One schedule entry inside a now/next card: time, optional game badge, headline, and subtitle. */
function EntryBlock({ entry, lang }: { entry: ScheduleEntryView; lang: PassLang }) {
  const headline = entry.game?.name || pick(entry.title, lang === "en" ? "en" : "hu");
  const english =
    !entry.game && lang === "both" && entry.title.en !== entry.title.hu ? entry.title.en : "";
  const sub = entry.game
    ? joined(entry.title, lang)
    : [english, joined(entry.note, lang)].filter(Boolean).join(" · ");
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <div className="flex min-w-0 items-center gap-3">
        <span
          className="shrink-0 font-mono text-[28px] font-bold leading-none tabular-nums"
          style={{ color: typeAccent(entry.type) }}
        >
          {entry.time}
        </span>
        {entry.game ? (
          <span
            className="shrink-0 rounded-md px-2.5 py-0.5 font-mono text-[20px] font-bold leading-none"
            style={{ background: entry.game.color_bg, color: entry.game.color_text }}
          >
            {entry.game.short}
          </span>
        ) : null}
        <span
          className="min-w-0 truncate text-[34px] font-extrabold leading-[1.15] tracking-[-0.01em]"
          data-allow-clip
        >
          {headline}
        </span>
      </div>
      {sub ? (
        <span className="truncate text-[24px] leading-tight text-ink-muted" data-allow-clip>
          {sub}
        </span>
      ) : null}
    </div>
  );
}

export function NowNextSlide({ pass }: { pass: LiveSchedulePass }) {
  const compact = useContext(CompactSlide);
  const live = pass.live;
  const labels = pass.content.labels;
  const fallback = {
    now: `${UI.hu.now} · ${UI.en.now}`,
    next: `${UI.hu.next} · ${UI.en.next}`,
    later: `${UI.hu.later} · ${UI.en.later}`,
  };
  const columns: Array<[string, ScheduleEntryView[], boolean]> = [
    [joined(labels.now, pass.lang) || fallback.now, live?.now ?? [], true],
    [joined(labels.next, pass.lang) || fallback.next, live?.next ?? [], false],
    [joined(labels.later, pass.lang) || fallback.later, live?.later ?? [], false],
  ];
  const empty = !live || columns.every(([, entries]) => entries.length === 0);
  return (
    <div className={`flex h-full flex-col ${compact ? "gap-3" : "gap-5"}`}>
      <div className="pr-[280px]">
        <Title pass={pass} size={56} />
      </div>
      {empty ? (
        <EmptyState pass={pass} />
      ) : (
        <div className="grid min-h-0 flex-1 grid-cols-3 gap-8">
          {columns.map(([label, entries, isNow]) => (
            <Card
              key={label}
              accent={entries[0] ? typeAccent(entries[0].type) : "#b89e9e"}
              className={`gap-3 overflow-hidden ${
                isNow && entries.length > 0 ? "border-brand-400/50 bg-brand-800/35" : ""
              }`}
            >
              <SectionLabel>{label}</SectionLabel>
              {entries.length === 0 ? (
                <span className="text-[30px] text-ink-dim">-</span>
              ) : (
                visible(entries).map((entry) => (
                  <EntryBlock key={entry.starts_at + entry.title.hu} entry={entry} lang={pass.lang} />
                ))
              )}
              {entries.length > visible(entries).length ? (
                <span className="text-[26px] font-semibold leading-tight text-ink-muted">
                  {uiMore(entries.length - visible(entries).length, pass.lang, "moreEntries")}
                </span>
              ) : null}
            </Card>
          ))}
        </div>
      )}
      <Footer pass={pass} />
    </div>
  );
}
