import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";

/** True once the web fonts are in, which changes how wide the text is. */
function useFontsReady(): boolean {
  const [ready, setReady] = useState(false);
  useEffect(() => {
    let cancelled = false;
    void document.fonts?.ready.then(() => {
      if (!cancelled) setReady(true);
    });
    return () => {
      cancelled = true;
    };
  }, []);
  return ready;
}

function overflows(element: HTMLDivElement): boolean {
  return (
    element.scrollHeight > element.clientHeight + 1 ||
    element.scrollWidth > element.clientWidth + 1
  );
}

/** Shows its content at the largest font size between `max` and `min` at which it fits
    the box, instead of cutting it off. Uses binary search to minimize layout reflows.
    The box needs a size of its own from its classes: a height or a maximum height for
    text that wraps, a width for a single line. Children size themselves in `em`.
    `watch` names the content, so a new text is fitted again. */
export function FitText({
  max,
  min,
  watch,
  className = "",
  children,
}: {
  max: number;
  min: number;
  watch: string;
  className?: string;
  children: ReactNode;
}) {
  const box = useRef<HTMLDivElement>(null);
  const fontsReady = useFontsReady();

  useLayoutEffect(() => {
    const element = box.current;
    if (!element) return;
    let width = 0;
    let height = 0;
    const fit = () => {
      // Ignore resize notifications caused by our own font-size changes.
      if (width === element.clientWidth && height === element.clientHeight && width > 0) return;
      element.style.fontSize = `${max}px`;
      if (max > min && overflows(element)) {
        let low = min;
        let high = max - 1;
        let best = min;
        while (low <= high) {
          const mid = (low + high) >> 1;
          element.style.fontSize = `${mid}px`;
          if (overflows(element)) {
            high = mid - 1;
          } else {
            best = mid;
            low = mid + 1;
          }
        }
        element.style.fontSize = `${best}px`;
      }
      width = element.clientWidth;
      height = element.clientHeight;
    };
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(element);
    return () => observer.disconnect();
  }, [max, min, watch, fontsReady]);

  return (
    <div ref={box} className={`overflow-hidden ${className}`} data-fit-text>
      {children}
    </div>
  );
}
