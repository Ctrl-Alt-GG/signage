import { useContext } from "react";
import { CompactSlide } from "../lib/stage";
import { QRCodeSVG } from "qrcode.react";

import type { Pass } from "../api/client";
import { joined } from "../lib/i18n";
import { Footer, Items, Kicker, Title } from "./common";

export function QrPanel({ value, label }: { value: string; label: string }) {
  const compact = useContext(CompactSlide);
  return (
    <div className={`flex w-[420px] shrink-0 flex-col items-center ${compact ? "mr-[220px] self-center" : "gap-1 self-end"}`}>
      <div className="flex size-[420px] items-center justify-center rounded-[24px] bg-white p-[30px]">
        <QRCodeSVG value={value} size={360} level="M" bgColor="#ffffff" fgColor="#130404" marginSize={0} />
      </div>
      {label ? <p className={`text-center font-medium leading-tight text-ink-muted ${compact ? "text-[22px]" : "text-[28px]"}`}>{label}</p> : null}
    </div>
  );
}

export function QrSlide({ pass }: { pass: Pass }) {
  const compact = useContext(CompactSlide);
  const link = pass.content.link;
  return (
    <div className="flex h-full gap-12">
      <div className={`flex min-w-0 flex-1 flex-col ${compact ? "gap-[6px]" : "gap-6"} pt-6`}>
        <Kicker pass={pass} />
        <Title pass={pass} size={72} />
        <div className="min-h-0 flex-1">
          <Items items={pass.content.items} lang={pass.lang} size={38} />
        </div>
        <Footer pass={pass} />
      </div>
      {link?.qr_payload ? <QrPanel value={link.qr_payload} label={joined(link.label, pass.lang) || link.url} /> : null}
    </div>
  );
}
