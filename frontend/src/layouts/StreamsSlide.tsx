import { Headphones, Radio } from "lucide-react";
import { useContext } from "react";

import type { LiveStreamsPass } from "../api/client";
import { UI, ui, uiMore } from "../lib/i18n";
import { CompactSlide } from "../lib/stage";
import { EmptyState, Footer, Title } from "./common";

const MAX_TILES = 4;

const UNAVAILABLE = { hu: UI.hu.streamsUnavailable, en: UI.en.streamsUnavailable };

function gridClassFor(count: number): string {
  if (count === 1) return "mx-auto w-full max-w-[1040px] grid-cols-1";
  if (count === 2) return "grid-cols-2 gap-8";
  if (count === 3) return "grid-cols-3 gap-6";
  return "grid-cols-4 gap-6";
}

export function StreamsSlide({ pass }: { pass: LiveStreamsPass }) {
  const compact = useContext(CompactSlide);
  const live = pass.live;
  const channels = live?.live ?? [];
  // Streams can't tell which channels are live, and has no recent list to show instead.
  // The slide says so: "nothing is live" would not be known to be true.
  const unavailable =
    channels.length === 0 && (live?.source_status === "unavailable" || Boolean(live?.empty));
  const shown = channels.slice(0, MAX_TILES);
  const more = Math.max(channels.length - MAX_TILES, 0);

  return (
    <div className={`flex h-full flex-col ${compact ? "gap-3" : "gap-5"}`}>
      <div className="pr-[280px]">
        <Title pass={pass} size={72} />
      </div>
      {shown.length === 0 ? (
        <EmptyState pass={pass} text={unavailable ? UNAVAILABLE : undefined} />
      ) : (
        <div className={`grid min-h-0 flex-1 ${gridClassFor(shown.length)}`}>
          {shown.map((channel) => (
            <div key={channel.id} className="surface flex min-h-0 flex-col overflow-hidden p-0">
              <div className="relative flex min-h-0 w-full flex-1 items-center justify-center bg-key-top">
                {channel.thumbnail_url ? (
                  <img
                    src={channel.thumbnail_url}
                    alt=""
                    className="size-full object-cover"
                    loading="lazy"
                  />
                ) : channel.audio_only ? (
                  <div className="flex flex-col items-center gap-3 text-accent-400/90" aria-hidden>
                    <Headphones size={shown.length <= 2 ? 96 : 64} strokeWidth={1.75} />
                  </div>
                ) : (
                  <Radio size={shown.length <= 2 ? 84 : 56} className="text-ink-dim/60" aria-hidden />
                )}
              </div>
              <div className="flex shrink-0 items-center gap-3 p-4">
                <span
                  className="block size-4 shrink-0 animate-pulse-dot rounded-full bg-brand-500"
                  aria-hidden
                />
                <span
                  className={`min-w-0 flex-1 truncate font-semibold leading-tight ${
                    shown.length <= 2 ? "text-[36px]" : "text-[30px]"
                  }`}
                  data-allow-clip
                >
                  {channel.name}
                </span>
                {channel.audio_only ? (
                  <span className="inline-flex h-[34px] shrink-0 items-center rounded-full border border-accent-400/60 bg-accent-400/15 px-3 text-[20px] font-semibold uppercase text-accent-400">
                    {ui("audio", pass.lang)}
                  </span>
                ) : null}
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="flex items-center gap-6">
        {/* Channels from an earlier answer are marked as such; the notice says enough. */}
        <Footer pass={pass} stale={Boolean(live?.stale) && !unavailable} />
        {more > 0 ? (
          <span className="text-[30px] text-ink-muted">
            {uiMore(more, pass.lang, "moreStreams")}
          </span>
        ) : null}
      </div>
    </div>
  );
}
