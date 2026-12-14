import { useContext } from "react";

import type { Pass } from "../api/client";
import { CompactSlide } from "../lib/stage";
import { Footer, Items, Kicker, Title } from "./common";

/** Consistent top clearance on the items column keeps it clear of the top-right clock
    and offline strip in both normal and notice-bar modes with zero vertical jump. */
export function ListSlide({ pass }: { pass: Pass }) {
  const compact = useContext(CompactSlide);
  return (
    <div className="flex h-full gap-12">
      <div className={`flex w-[560px] shrink-0 flex-col ${compact ? "gap-2 pt-2" : "gap-4 pt-4"}`}>
        <Kicker pass={pass} />
        <Title pass={pass} size={72} />
        <Footer pass={pass} />
      </div>
      <div className="min-w-0 flex-1 pt-[54px]">
        <Items items={pass.content.items} lang={pass.lang} />
      </div>
    </div>
  );
}
