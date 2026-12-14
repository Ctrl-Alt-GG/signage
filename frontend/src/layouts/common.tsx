import type { IconName } from "lucide-react/dynamic";
import { lazy, Suspense, useContext, type ReactNode } from "react";
import { ErrorBoundary } from "react-error-boundary";
import { CompactSlide } from "../lib/stage";
import { FitText } from "../components/FitText";

import type { Bilingual, Pass, PassLang, SlideItem } from "../api/client";
import { Markdown } from "../components/Markdown";
import { Text, UI, joined, pick, ui } from "../lib/i18n";

export function Kicker({ pass }: { pass: Pass }) {
  const text = joined(pass.content.kicker, pass.lang);
  if (!text) return null;
  return (
    <p className="text-[30px] font-semibold uppercase leading-tight tracking-[0.12em] text-ink-muted">
      {text}
    </p>
  );
}

export function Title({ pass, size = 72 }: { pass: Pass; size?: number }) {
  return (
    <div style={{ fontSize: useContext(CompactSlide) ? Math.min(size, 52) : size }} className="max-w-[1400px]">
      <Text
        text={pass.content.title}
        lang={pass.lang}
        as="h1"
        className="font-extrabold leading-[1.1] tracking-[-0.02em] [text-wrap:balance]"
        secondaryClassName="text-[0.7em] font-semibold"
      />
    </div>
  );
}

export function Body({ pass, size = 44 }: { pass: Pass; size?: number }) {
  const body = pass.content.body;
  if (!body) return null;
  if (pass.lang !== "both") {
    const value = pick(body, pass.lang);
    return value ? (
      <p className="clamp-3 max-w-[1400px] font-medium leading-[1.3]" style={{ fontSize: size }}>
        <Markdown text={value} />
      </p>
    ) : null;
  }
  const hu = pick(body, "hu");
  const en = body.en && body.en !== body.hu ? body.en : "";
  return (
    <div className="max-w-[1400px] space-y-2">
      {hu ? (
        <p className="clamp-3 font-medium leading-[1.3]" style={{ fontSize: size }}>
          <Markdown text={hu} />
        </p>
      ) : null}
      {en ? (
        <p className="clamp-2 font-medium leading-[1.3] text-ink-muted" style={{ fontSize: size * 0.7 }}>
          <Markdown text={en} />
        </p>
      ) : null}
    </div>
  );
}

export function Footer({ pass, stale = false }: { pass: Pass; stale?: boolean }) {
  const text = joined(pass.content.footer, pass.lang);
  if (!text && !stale) return null;
  return (
    <p className="mt-auto flex items-center gap-4 text-[28px] font-medium leading-tight text-ink-muted">
      {text ? <Markdown text={text} /> : null}
      {stale ? (
        <span className="badge badge-outline h-[36px] border-ink-dim px-3 text-[22px] text-ink-dim">
          {ui("stale", pass.lang)}
        </span>
      ) : null}
    </p>
  );
}

const DynamicIcon = lazy(() =>
  import("lucide-react/dynamic").then(({ DynamicIcon }) => ({ default: DynamicIcon })),
);

export function ItemIcon({ name, index }: { name?: string; index: number }) {
  return (
    <span
      className="flex w-[48px] shrink-0 justify-center font-mono font-bold leading-none text-brand-500 tabular"
      style={{ fontSize: "0.9em", paddingTop: "0.15em" }}
    >
      {name ? (
        <ErrorBoundary key={name} fallback={<>{index + 1}</>}>
          <Suspense fallback={index + 1}>
            <DynamicIcon name={name as IconName} size="1em" strokeWidth={2.5}
              aria-hidden fallback={() => <>{index + 1}</>} />
          </Suspense>
        </ErrorBoundary>
      ) : (
        index + 1
      )}
    </span>
  );
}

export function Items({
  items,
  lang,
  size = 40,
  className = "",
}: {
  items: SlideItem[];
  lang: PassLang;
  size?: number;
  className?: string;
}) {
  const shown = items.slice(0, 6);

  return (
    <FitText max={size} min={22} watch={JSON.stringify([lang, shown])} className="h-full min-h-0">
      <ol className={`flex h-full flex-col gap-[0.25em] justify-evenly ${className}`}>
        {shown.map((item, index) => (
          <li key={index} className="flex items-start gap-4 leading-[1.3]">
            <ItemIcon name={item.icon} index={index} />
            <span className="min-w-0 font-medium">
              {lang === "both" ? (
                <>
                  <span className="block">
                    <Markdown text={item.hu} />
                  </span>
                  {item.en && item.en !== item.hu ? (
                    <span className="block text-[0.72em] text-ink-muted">
                      <Markdown text={item.en} />
                    </span>
                  ) : null}
                </>
              ) : (
                <span className="block">
                  <Markdown text={pick(item, lang)} />
                </span>
              )}
            </span>
          </li>
        ))}
      </ol>
    </FitText>
  );
}

/** The slide's own text for having nothing to show, or `text` when there is more to say. */
export function EmptyState({ pass, text: empty = pass.content.empty }: { pass: Pass; text?: Bilingual }) {
  const hu = pick(empty, "hu") || UI.hu.nothing;
  const en = empty?.en && empty.en !== empty.hu ? empty.en : UI.en.nothing;
  if (pass.lang === "en") {
    return (
      <div className="flex flex-1 items-center text-ink-muted">
        <p className="text-[44px] font-medium">{pick(empty, "en") || UI.en.nothing}</p>
      </div>
    );
  }
  return (
    <div className="flex flex-1 flex-col justify-center gap-2 text-ink-muted">
      <p className="text-[44px] font-medium">{hu}</p>
      {pass.lang === "both" ? <p className="text-[32px]">{en}</p> : null}
    </div>
  );
}

export function Card({
  children,
  className = "",
  accent,
}: {
  children: ReactNode;
  className?: string;
  accent?: string;
}) {
  return (
    <div
      className={`surface flex flex-col ${useContext(CompactSlide) ? "px-5 py-2" : "p-6"} ${className}`}
      style={accent ? { borderLeft: `6px solid ${accent}` } : undefined}
    >
      {children}
    </div>
  );
}

export function typeAccent(type: string): string {
  if (type === "break") return "#e8b923";
  if (type === "highlight") return "#aa0000";
  return "rgba(170, 0, 0, 0.6)";
}

export function SectionLabel({ children }: { children: ReactNode }) {
  return (
    <p className="text-[26px] font-semibold uppercase leading-none tracking-[0.12em] text-ink-muted">
      {children}
    </p>
  );
}
