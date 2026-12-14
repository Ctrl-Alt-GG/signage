import { AlertTriangle, Info, OctagonAlert } from "lucide-react";
import { useState } from "react";
import { useInterval } from "usehooks-ts";

import { Clock } from "./Clock";
import { FitText } from "./FitText";
import type { Announcement, Lang, PassLang } from "../api/client";
import { UI, pick, ui } from "../lib/i18n";

const LEVEL_META = {
  info: {
    Icon: Info,
    labelKey: "levelInfo" as const,
    bar: "bg-field/90 text-ink border border-white/20",
    pill: "bg-white/12 text-ink",
    takeoverBorder: "border-ink-muted",
    takeoverTint: "bg-key-top/95",
  },
  warning: {
    Icon: AlertTriangle,
    labelKey: "levelWarning" as const,
    bar: "bg-accent-400 text-field border border-accent-500",
    pill: "bg-field/15 text-field",
    takeoverBorder: "border-accent-400",
    takeoverTint: "bg-accent-400/18",
  },
  urgent: {
    Icon: OctagonAlert,
    labelKey: "levelUrgent" as const,
    bar: "bg-brand-600 text-ink border border-brand-400/50",
    pill: "bg-black/30 text-ink",
    takeoverBorder: "border-brand-500",
    takeoverTint: "bg-brand-600/25",
  },
} as const;

export function LangPill({ lang }: { lang: PassLang }) {
  if (lang === "both") return null;
  return (
    <span className="inline-flex h-[42px] items-center rounded-full border border-ink-dim/60 bg-field/80 px-4 text-[24px] font-semibold uppercase text-ink-muted">
      {lang}
    </span>
  );
}

export function TopRight({
  offline,
  showClock,
  timeZone,
  lang,
}: {
  offline: boolean;
  showClock: boolean;
  timeZone: string;
  lang: PassLang;
}) {
  return (
    <div
      className={`absolute right-0 flex items-center gap-4 ${offline ? "top-[5px] origin-top-right scale-50" : "top-[8px]"}`}
      data-chrome="top-right"
    >
      <LangPill lang={lang} />
      {showClock ? <Clock timeZone={timeZone} lang={lang === "en" ? "en" : "hu"} /> : null}
    </div>
  );
}

export function Progress({ durationMs, passKey }: { durationMs: number; passKey: string }) {
  return (
    <div
      className="absolute bottom-0 left-0 h-[4px] w-full overflow-hidden rounded-full bg-ink-dim/30"
      data-chrome="progress"
    >
      <div
        key={`${passKey}:${durationMs}`}
        className="h-full w-full origin-left bg-brand-500/80"
        style={{ animation: `signage-progress ${durationMs}ms linear forwards` }}
      />
    </div>
  );
}

/** Says that the screen has lost the server, in words: what it shows may be out of date. */
export function OfflineNote({ visible }: { visible: boolean }) {
  if (!visible) return null;
  return (
    <span
      className="absolute right-0 top-[28px] flex h-[24px] items-center gap-2 rounded-full border border-ink-dim/70 bg-field/90 px-2.5 text-[16px] font-medium text-ink-muted"
      data-chrome="offline"
      role="status"
    >
      <span className="block size-2.5 rounded-full bg-accent-400" aria-hidden />
      {UI.hu.offline} · {UI.en.offline}
    </span>
  );
}

/* Both languages fit the bar side by side while they are short. A longer announcement is
   shown one language at a time, each with the bar to itself. */
const SHORT_ENOUGH_FOR_BOTH = 70;
const PAGE_MS = 8_000;

type BarPage = { announcement: Announcement; langs: Lang[] };

/** What the bar shows, in turn: every announcement, and a long one once per language. */
export function barPages(announcements: Announcement[]): BarPage[] {
  return announcements.flatMap((announcement) => {
    const hu = pick(announcement.text, "hu");
    const en = pick(announcement.text, "en");
    if (en === hu) return [{ announcement, langs: ["hu" as const] }];
    if (Math.max(hu.length, en.length) <= SHORT_ENOUGH_FOR_BOTH) {
      return [{ announcement, langs: ["hu" as const, "en" as const] }];
    }
    return [
      { announcement, langs: ["hu" as const] },
      { announcement, langs: ["en" as const] },
    ];
  });
}

export function AnnouncementBar({ announcements }: { announcements: Announcement[] }) {
  const pages = barPages(announcements);
  const [turn, setTurn] = useState(0);
  useInterval(() => setTurn((value) => value + 1), pages.length > 1 ? PAGE_MS : null);
  const pageIndex = pages.length > 0 ? turn % pages.length : 0;
  const page = pages[pageIndex];
  if (!page) return null;

  const { announcement, langs } = page;
  const both = langs.length > 1;
  const hu = pick(announcement.text, "hu");
  const en = pick(announcement.text, "en");
  const meta = LEVEL_META[announcement.level];
  const LevelIcon = meta.Icon;

  return (
    <div
      className={`absolute bottom-[min(12px,calc(100%-80px))] left-0 flex h-[80px] w-full items-center gap-5 rounded-[16px] px-6 ${meta.bar}`}
      data-chrome="announcement"
      role="status"
    >
      <span
        className={`flex shrink-0 items-center justify-center rounded-xl p-2 ${meta.pill}`}
        aria-hidden
      >
        <LevelIcon size={32} strokeWidth={2.5} />
      </span>
      {/* The text is never cut off: it gets smaller until all of it is in the bar. */}
      <FitText
        max={34}
        min={16}
        watch={JSON.stringify([announcement.id, langs, hu, en])}
        className="max-h-[76px] min-w-0 flex-1 py-[0.06em] font-semibold leading-[1.15]"
      >
        {both ? (
          <>
            <span className="block whitespace-nowrap">{hu}</span>
            <span className="block whitespace-nowrap text-[0.76em] font-normal opacity-85">
              {en}
            </span>
          </>
        ) : (
          <span className="block">{pick(announcement.text, langs[0] ?? "hu")}</span>
        )}
      </FitText>
      {pages.length > 1 ? (
        <span
          className={`shrink-0 rounded-full px-3 py-1 font-mono text-[20px] font-bold tabular-nums ${meta.pill}`}
          aria-hidden
        >
          {pageIndex + 1}/{pages.length}
        </span>
      ) : null}
    </div>
  );
}

export function Takeover({ announcement }: { announcement: Announcement }) {
  const hu = pick(announcement.text, "hu");
  const en = announcement.text.en !== hu ? pick(announcement.text, "en") : "";
  const meta = LEVEL_META[announcement.level];
  const LevelIcon = meta.Icon;

  return (
    <section
      // The top padding clears the top-right clock and offline strip cleanly.
      className={`surface flex h-full w-full flex-col justify-center gap-4 border-l-[14px] px-16 pb-8 pt-[60px] ${meta.takeoverBorder} ${meta.takeoverTint}`}
      data-chrome="takeover"
      role="alert"
    >
      <div className="flex shrink-0 items-center gap-3">
        <span
          className={`inline-flex items-center gap-2.5 rounded-full px-4 py-1.5 text-[24px] font-bold uppercase tracking-[0.1em] ${meta.bar}`}
        >
          <LevelIcon size={24} strokeWidth={2.5} aria-hidden />
          {ui(meta.labelKey, en ? "both" : "hu")}
        </span>
      </div>
      {/* A takeover is what must be read: an evacuation, a match call. All of it is
          shown, in type as large as the screen has room for. */}
      <FitText
        max={68}
        min={26}
        watch={JSON.stringify([announcement.id, hu, en])}
        className="min-h-0 max-h-full flex-1 py-[0.1em]"
      >
        <p className="font-extrabold leading-[1.1]">{hu}</p>
        {en ? (
          <p className="mt-[0.35em] text-[0.72em] font-semibold leading-[1.15] text-ink-muted">
            {en}
          </p>
        ) : null}
      </FitText>
    </section>
  );
}
