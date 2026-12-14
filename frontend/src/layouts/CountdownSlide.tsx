import { Fragment, useContext, useState } from "react";
import { useInterval } from "usehooks-ts";

import type { LiveClockPass } from "../api/client";
import { serverNow } from "../lib/clock";
import { UI, ui } from "../lib/i18n";
import { CompactSlide } from "../lib/stage";
import { Body, Kicker, Title } from "./common";

function useRemainingSeconds(targetIso: string | undefined): number {
  const targetMs = targetIso ? Date.parse(targetIso) : Number.NaN;
  const [, setTick] = useState(0);
  const remaining = Number.isFinite(targetMs)
    ? Math.max(0, Math.floor((targetMs - serverNow()) / 1000))
    : 0;
  useInterval(() => setTick((n) => n + 1), remaining > 0 ? 1000 : null);
  return remaining;
}

export function CountdownSlide({ pass }: { pass: LiveClockPass }) {
  const compact = useContext(CompactSlide);
  const live = pass.live;
  const remaining = useRemainingSeconds(live?.target);
  const completed = Boolean(live?.passed) || remaining <= 0;

  const days = Math.floor(remaining / 86_400);
  const hours = Math.floor((remaining % 86_400) / 3600);
  const minutes = Math.floor((remaining % 3600) / 60);
  const seconds = remaining % 60;

  const blocks: Array<[number, string]> = [
    [hours, ui("hours", pass.lang)],
    [minutes, ui("minutes", pass.lang)],
    [seconds, ui("seconds", pass.lang)],
  ];
  if (days > 0) blocks.unshift([days, ui("days", pass.lang)]);

  return (
    <div className={`flex h-full flex-col justify-center ${compact ? "gap-2" : "gap-5"} pr-[280px]`}>
      <Kicker pass={pass} />
      <Title pass={pass} size={80} />
      {live ? (
        completed ? (
          pass.lang === "both" ? (
            <p className={`${compact ? "text-[80px]" : "text-[112px]"} font-extrabold leading-none text-brand-400`}>
              <span className="block">{UI.hu.started}</span>
              <span className="block text-[0.72em] text-ink-muted">{UI.en.started}</span>
            </p>
          ) : (
            <p className={`${compact ? "text-[80px]" : "text-[112px]"} font-extrabold leading-none text-brand-400`}>
              {ui("started", pass.lang)}
            </p>
          )
        ) : (
          <div className="flex items-start gap-4" data-testid="countdown">
            {blocks.map(([value, label], idx) => (
              <Fragment key={label}>
                {idx > 0 ? (
                  <span
                    className={`${compact ? "pt-4 text-[72px]" : "pt-6 text-[96px]"} font-mono font-bold leading-none text-brand-500/80`}
                    aria-hidden
                  >
                    :
                  </span>
                ) : null}
                <div className="flex flex-col items-center">
                  <span
                    className={`surface flex items-center justify-center rounded-[20px] font-mono font-bold leading-none tabular-nums ${
                      compact ? "min-w-[144px] px-5 py-3 text-[92px]" : "min-w-[180px] px-6 py-4 text-[124px]"
                    }`}
                  >
                    {String(value).padStart(2, "0")}
                  </span>
                  <span
                    className={`mt-2 font-medium uppercase tracking-[0.12em] text-ink-muted ${
                      compact ? "text-[22px]" : "text-[28px]"
                    }`}
                  >
                    {label}
                  </span>
                </div>
              </Fragment>
            ))}
          </div>
        )
      ) : null}
      <Body pass={pass} size={compact ? 32 : 40} />
    </div>
  );
}
