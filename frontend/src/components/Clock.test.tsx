import { act, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { syncClock } from "../lib/clock";
import { Clock } from "./Clock";

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

it("reuses the formatter across ticks and follows language, zone and daylight saving", () => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-03-29T00:59:58Z"));
  syncClock("2026-03-29T00:59:58Z");
  const format = vi.spyOn(Intl, "DateTimeFormat");
  const view = render(<Clock timeZone="Europe/Budapest" lang="hu" />);
  expect(screen.getByText("01:59")).toBeInTheDocument();
  act(() => vi.advanceTimersByTime(2000));
  expect(screen.getByText("03:00")).toBeInTheDocument();
  expect(format).toHaveBeenCalledTimes(1);
  view.rerender(<Clock timeZone="UTC" lang="en" />);
  expect(screen.getByText("01:00")).toBeInTheDocument();
  expect(format).toHaveBeenLastCalledWith("en-GB", expect.objectContaining({ timeZone: "UTC" }));
});
