import { useContext } from "react";
import { QRCodeSVG } from "qrcode.react";

import type { Pass } from "../api/client";
import { joined } from "../lib/i18n";
import { CompactSlide } from "../lib/stage";
import { Footer, Items, Kicker, Title } from "./common";

/** QR panel stays anchored flush-right in both normal and compact modes (below the top-right
    clock/offline strip), avoiding any horizontal jump when a notice bar activates. */
export function QrPanel({ value, label }: { value: string; label: string }) {
  const compact = useContext(CompactSlide);
  return (
    <div
      className={`flex shrink-0 flex-col items-center self-end ${
        compact ? "w-[380px] gap-1" : "w-[400px] gap-2"
      }`}
    >
      <div
        className={`flex items-center justify-center rounded-[20px] bg-white ${
          compact ? "size-[380px] p-[10px]" : "size-[400px] p-[20px]"
        }`}
      >
        <QRCodeSVG
          value={value}
          size={360}
          level="M"
          bgColor="#ffffff"
          fgColor="#130404"
          marginSize={0}
        />
      </div>
      {label ? (
        <p
          className={`text-center font-medium leading-none text-ink-muted ${
            compact ? "text-[20px]" : "text-[24px]"
          }`}
        >
          {label}
        </p>
      ) : null}
    </div>
  );
}

export function QrSlide({ pass }: { pass: Pass }) {
  const compact = useContext(CompactSlide);
  const link = pass.content.link;
  return (
    <div className="flex h-full gap-10">
      <div className={`flex min-w-0 flex-1 flex-col ${compact ? "gap-2 pt-2" : "gap-5 pt-4"}`}>
        <Kicker pass={pass} />
        <Title pass={pass} size={72} />
        <div className="min-h-0 flex-1">
          <Items items={pass.content.items} lang={pass.lang} size={38} />
        </div>
        <Footer pass={pass} />
      </div>
      {link?.qr_payload ? (
        <QrPanel value={link.qr_payload} label={joined(link.label, pass.lang) || link.url} />
      ) : null}
    </div>
  );
}
