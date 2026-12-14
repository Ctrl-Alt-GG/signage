import { useEffect, useMemo, useState } from "react";

import { serverNow } from "../lib/clock";

export function Clock({ timeZone, lang }: { timeZone: string; lang: "hu" | "en" }) {
  const formatter = useMemo(
    () =>
      new Intl.DateTimeFormat(lang === "hu" ? "hu-HU" : "en-GB", {
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
        timeZone,
      }),
    [lang, timeZone],
  );
  const [minute, setMinute] = useState(() => Math.floor(serverNow() / 60_000));

  useEffect(() => {
    const msIntoMinute = ((serverNow() % 60_000) + 60_000) % 60_000;
    const delay = msIntoMinute === 0 ? 60_000 : 60_000 - msIntoMinute;
    const timer = window.setTimeout(() => {
      setMinute(Math.floor(serverNow() / 60_000));
    }, delay);
    return () => window.clearTimeout(timer);
  }, [minute]);

  return (
    <div className="font-mono text-[40px] leading-none text-ink-muted tabular-nums" data-testid="clock">
      {formatter.format(minute * 60_000)}
    </div>
  );
}
