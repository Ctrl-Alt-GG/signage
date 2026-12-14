import { useContext } from "react";

import type { LiveSchedulePass } from "../api/client";
import { joined, pick } from "../lib/i18n";
import { CompactSlide } from "../lib/stage";
import { EmptyState, Footer, Title, typeAccent } from "./common";

const ROWS = 6;

/** A timeline of the current slot and the next five: time, game pill, headline, and subtitle.
    Notes are left out on purpose; the room reads this from metres away. */
export function ScheduleSlide({ pass }: { pass: LiveSchedulePass }) {
  const compact = useContext(CompactSlide);
  const rows = (pass.live?.upcoming ?? []).slice(0, ROWS);
  const nowKeys = new Set(
    (pass.live?.now ?? []).map((entry) => `${entry.starts_at}:${entry.title.hu}`),
  );

  return (
    <div className={`flex h-full flex-col ${compact ? "gap-2" : "gap-3"}`}>
      <div className="pr-[280px]">
        <Title pass={pass} size={56} />
      </div>
      {rows.length === 0 ? (
        <EmptyState pass={pass} />
      ) : (
        <ol className="flex min-h-0 flex-1 flex-col">
          {rows.map((entry, index) => {
            const accent = typeAccent(entry.type);
            const isNow = nowKeys.has(`${entry.starts_at}:${entry.title.hu}`);
            const headline = entry.game?.name || pick(entry.title, pass.lang === "en" ? "en" : "hu");
            const sub = entry.game
              ? joined(entry.title, pass.lang)
              : pass.lang === "both" && entry.title.en !== entry.title.hu
                ? entry.title.en
                : "";
            return (
              <li
                key={entry.starts_at + entry.title.hu}
                className={`flex min-h-0 flex-1 items-stretch gap-5 leading-tight ${
                  isNow ? "rounded-xl border border-brand-500/45 bg-brand-600/18 px-4" : "px-4"
                }`}
              >
                <span
                  className="flex w-[124px] shrink-0 items-center font-mono text-[32px] font-bold tabular-nums"
                  style={{ color: accent }}
                >
                  {entry.time}
                </span>
                <span className="flex w-[24px] shrink-0 flex-col items-center" aria-hidden>
                  <span
                    className={`w-[2px] flex-1 ${index === 0 ? "bg-transparent" : "bg-ink-dim/45"}`}
                  />
                  <span
                    className={`block shrink-0 rounded-full ${isNow ? "size-[16px]" : "size-[12px]"}`}
                    style={{ background: accent }}
                  />
                  <span
                    className={`w-[2px] flex-1 ${index === rows.length - 1 ? "bg-transparent" : "bg-ink-dim/45"}`}
                  />
                </span>
                <span className="flex min-w-0 flex-1 items-center gap-4">
                  {entry.game ? (
                    <span
                      className="shrink-0 rounded-lg px-3 py-1 font-mono text-[22px] font-bold leading-none"
                      style={{
                        background: entry.game.color_bg,
                        color: entry.game.color_text,
                      }}
                    >
                      {entry.game.short}
                    </span>
                  ) : null}
                  <span className="flex min-w-0 flex-1 items-baseline gap-4">
                    <span
                      className={`shrink-0 font-extrabold tracking-[-0.01em] ${
                        compact ? "text-[32px]" : "text-[36px]"
                      }`}
                    >
                      {headline}
                    </span>
                    {sub ? (
                      <span className="min-w-0 truncate text-[24px] text-ink-muted" data-allow-clip>
                        {sub}
                      </span>
                    ) : null}
                  </span>
                </span>
              </li>
            );
          })}
        </ol>
      )}
      <Footer pass={pass} />
    </div>
  );
}
