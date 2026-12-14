import { Lock, LockOpen } from "lucide-react";
import { useContext } from "react";

import type { Pass } from "../api/client";
import { FitText } from "../components/FitText";
import { joined, ui } from "../lib/i18n";
import { CompactSlide } from "../lib/stage";
import { Body, Title } from "./common";
import { QrPanel } from "./QrSlide";

export function CredentialsSlide({ pass }: { pass: Pass }) {
  const compact = useContext(CompactSlide);
  const wifi = pass.content.wifi_credentials;
  const isOpen = wifi?.password === null;
  const rows = wifi
    ? [
        { key: "ssid", label: ui("network", pass.lang), value: wifi.ssid },
        ...(wifi.password === null
          ? []
          : [{ key: "password", label: ui("password", pass.lang), value: wifi.password }]),
      ]
    : [];
  const link = pass.content.link;

  return (
    <div className="flex h-full gap-10">
      <div className={`flex min-w-0 flex-1 flex-col ${compact ? "gap-2 pt-0" : "gap-4 pt-1"}`}>
        <div className="flex flex-wrap items-center gap-5">
          <Title pass={pass} size={68} />
          {wifi ? (
            <span className="inline-flex items-center gap-2 rounded-full border border-white/20 bg-black/50 px-4 py-1.5 text-[22px] font-semibold text-ink-muted">
              {isOpen ? (
                <LockOpen size={20} aria-hidden />
              ) : (
                <Lock size={20} className="text-accent-400" aria-hidden />
              )}
              {isOpen ? ui("openNetwork", pass.lang) : ui("protectedNetwork", pass.lang)}
            </span>
          ) : null}
        </div>
        <div
          className={`surface flex flex-col ${compact ? "gap-2 px-7 py-2.5" : "gap-3.5 px-8 py-4"}`}
        >
          {rows.map(({ key, label, value }) => (
            <div key={key} className="flex min-w-0 flex-col gap-1">
              <span className="text-[22px] font-semibold uppercase tracking-[0.08em] text-ink-muted">
                {label}
              </span>
              <div
                className={`rounded-xl border border-white/20 bg-black/60 ${
                  compact ? "px-4 py-1.5" : "px-5 py-2"
                }`}
              >
                <FitText max={compact ? 46 : 54} min={22} watch={value} className="max-h-[76px] w-full">
                  <span className="block whitespace-pre-wrap break-all font-mono font-semibold leading-tight tabular-nums">
                    <code data-credential-value={key} className="font-mono text-[1em]">
                      {value}
                    </code>
                  </span>
                </FitText>
              </div>
            </div>
          ))}
        </div>
        <Body pass={pass} size={compact ? 28 : 34} />
      </div>
      {link?.qr_payload ? (
        <QrPanel value={link.qr_payload} label={joined(link.label, pass.lang)} />
      ) : null}
    </div>
  );
}
