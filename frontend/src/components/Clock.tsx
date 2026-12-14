import { useMemo, useState } from "react";
import { useInterval } from "usehooks-ts";

import { serverNow } from "../lib/clock";

export function Clock({ timeZone, lang }: { timeZone: string; lang: "hu" | "en" }) {
  const formatter = useMemo(() =>
    new Intl.DateTimeFormat(lang === "hu" ? "hu-HU" : "en-GB", {
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
      timeZone,
    }), [lang, timeZone]);
  const [minute, setMinute] = useState(() => Math.floor(serverNow() / 60_000));
  useInterval(() => setMinute(Math.floor(serverNow() / 60_000)), 1000);
  return (
    <div className="font-mono text-[44px] leading-none text-ink-muted tabular" data-testid="clock">
      {formatter.format(minute * 60_000)}
    </div>
  );
}
