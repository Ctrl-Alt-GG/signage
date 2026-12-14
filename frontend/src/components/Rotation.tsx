import { useEffect, useMemo, useState, type ReactNode } from "react";
import { ErrorBoundary } from "react-error-boundary";

import type { Pass } from "../api/client";
import { Progress } from "./Chrome";
import { SlidePass } from "./SlidePass";

/** Rotates through passes one active slide at a time with a CSS fade-in.
    Inactive slides unmount so background thumbnails are not re-fetched and ResizeObservers
    only run for the visible slide. Editing the visible duration restarts its timer and
    progress bar; reordering preserves the active pass if it is still in the rotation.

    A pass that fails to render is skipped instead of taking the screen down, and is tried
    again when its data changes. */
export function Rotation({
  passes,
  showProgress,
  frozen,
  empty,
  onPassChange,
}: {
  passes: Pass[];
  showProgress: boolean;
  frozen: boolean;
  /** Shown when no pass is left to show. */
  empty: ReactNode;
  onPassChange: (pass: Pass) => void;
}) {
  // The pass as it was when it failed. The same key with other data is another try.
  const [failed, setFailed] = useState<ReadonlyMap<string, Pass>>(new Map());
  const shown = useMemo(
    () => passes.filter((pass) => failed.get(pass.key) !== pass),
    [passes, failed],
  );

  const [activeKey, setActiveKey] = useState<string | null>(null);
  const index = useMemo(() => {
    if (shown.length === 0) return -1;
    if (activeKey !== null) {
      const found = shown.findIndex((pass) => pass.key === activeKey);
      if (found >= 0) return found;
    }
    return 0;
  }, [shown, activeKey]);

  const current = index >= 0 ? shown[index] : undefined;
  const currentKey = current?.key;
  const duration = current?.duration_ms;
  const rotates = !frozen && shown.length > 1;

  useEffect(() => {
    if (!current) return;
    if (current.key !== activeKey) {
      setActiveKey(current.key);
    }
    onPassChange(current);
  }, [current, activeKey, onPassChange]);

  // The timer belongs to the pass that is showing. It depends on the key and the duration,
  // not on the pass object, so polling the same passes does not restart the slide timer.
  useEffect(() => {
    if (!rotates || currentKey === undefined || duration === undefined) return;
    const timer = window.setTimeout(() => {
      const pos = shown.findIndex((pass) => pass.key === currentKey);
      const next = shown[(pos + 1) % shown.length];
      if (next) setActiveKey(next.key);
    }, duration);
    return () => window.clearTimeout(timer);
    // Intentionally excludes `shown` identity changes so bundle polls do not reset the timer.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rotates, currentKey, duration, shown.length]);

  if (!current) return <>{empty}</>;

  return (
    <div className="relative h-full w-full overflow-hidden">
      <div key={current.key} className="animate-slide-enter h-full w-full">
        <ErrorBoundary
          key={current.key}
          fallback={null}
          onError={(error) => {
            console.error(`slide ${current.key} could not be shown and is skipped`, error);
            const next = shown[(index + 1) % shown.length];
            if (next && next.key !== current.key) setActiveKey(next.key);
            setFailed((before) => new Map(before).set(current.key, current));
          }}
        >
          <SlidePass pass={current} />
        </ErrorBoundary>
      </div>
      {showProgress && rotates ? (
        <Progress durationMs={current.duration_ms} passKey={current.key} />
      ) : null}
    </div>
  );
}
