import { useContext } from "react";

import type { LiveProjectilePass } from "../api/client";
import { uiMore } from "../lib/i18n";
import { CompactSlide } from "../lib/stage";
import { EmptyState, Footer, Title } from "./common";

const MAX_CARDS = 8;

function capacityOf(server: {
  online_players?: number | null;
  max_players?: number | null;
  players_text: string;
}): { online: number | null; max: number | null } {
  if (typeof server.online_players === "number" && typeof server.max_players === "number") {
    return { online: server.online_players, max: server.max_players };
  }
  const match = server.players_text.match(/^(\d+)\s*\/\s*(\d+)$/);
  if (match) {
    return { online: Number(match[1]), max: Number(match[2]) };
  }
  return { online: null, max: null };
}

export function ServersSlide({ pass }: { pass: LiveProjectilePass }) {
  const compact = useContext(CompactSlide);
  const live = pass.live;
  const servers = live?.servers ?? [];
  const more = Math.max(servers.length - MAX_CARDS, 0);

  return (
    <div className={`flex h-full flex-col ${compact ? "gap-3" : "gap-5"}`}>
      <div className="pr-[280px]">
        <Title pass={pass} size={72} />
      </div>
      {servers.length === 0 ? (
        <EmptyState pass={pass} />
      ) : (
        <div className={`grid min-h-0 flex-1 grid-cols-4 grid-rows-2 ${compact ? "gap-4" : "gap-6"}`}>
          {servers.slice(0, MAX_CARDS).map((server, index) => {
            const { online, max } = capacityOf(server);
            const hasCount = online !== null && max !== null && max > 0;
            const isEmpty = hasCount && online === 0;
            const ratio = hasCount ? Math.min(100, Math.round((online / max) * 100)) : 0;

            return (
              // Two servers can share a game and a name, so their place in the list is the key.
              <div
                key={index}
                className={`surface flex min-h-0 flex-col overflow-hidden p-0 ${
                  isEmpty ? "opacity-65" : ""
                }`}
              >
                <div
                  className={`flex shrink-0 items-center justify-between gap-3 px-5 font-bold leading-none ${
                    compact ? "h-[46px]" : "h-[52px]"
                  }`}
                  style={{ background: server.color_bg, color: server.color_text }}
                >
                  <span className="min-w-0 truncate text-[26px]" data-allow-clip>
                    {server.game_short}
                  </span>
                  <span className="shrink-0 font-mono text-[30px] tabular-nums">
                    {server.players_text}
                  </span>
                </div>
                <div className="flex min-h-0 flex-1 flex-col justify-center gap-1 px-5 py-2">
                  <span
                    className={`min-w-0 truncate font-semibold leading-tight ${
                      compact ? "text-[26px]" : "text-[30px]"
                    }`}
                    data-allow-clip
                  >
                    {server.name}
                  </span>
                  {server.info ? (
                    <span
                      className="min-w-0 truncate font-mono text-[20px] leading-tight text-ink-muted"
                      data-allow-clip
                    >
                      {server.info}
                    </span>
                  ) : null}
                </div>
                {hasCount ? (
                  <div className="h-[6px] w-full shrink-0 bg-white/10" aria-hidden>
                    <div
                      className="h-full transition-[width] duration-300"
                      style={{ width: `${ratio}%`, background: server.color_bg }}
                    />
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      )}
      <div className="flex items-center gap-6">
        <Footer pass={pass} stale={Boolean(live?.stale)} />
        {more > 0 ? <span className="text-[30px] text-ink-muted">{uiMore(more, pass.lang)}</span> : null}
      </div>
    </div>
  );
}
