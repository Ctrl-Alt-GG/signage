import { useContext } from "react";
import { CompactSlide } from "../lib/stage";
import type { Pass } from "../api/client";
import { Footer, Items, Kicker, Title } from "./common";

export function ListSlide({ pass }: { pass: Pass }) {
  const compact = useContext(CompactSlide);
  return (
    <div className="flex h-full gap-12">
      <div className={`flex w-[560px] shrink-0 flex-col ${compact ? "gap-[6px]" : "gap-4"} pt-6`}>
        <Kicker pass={pass} />
        <Title pass={pass} size={72} />
        <Footer pass={pass} />
      </div>
      <div className={compact ? "min-w-0 flex-1 pt-14" : "min-w-0 flex-1 pt-6"}>
        <Items items={pass.content.items} lang={pass.lang} />
      </div>
    </div>
  );
}
