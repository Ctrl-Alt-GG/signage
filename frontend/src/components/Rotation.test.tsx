import { act, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { LiveBracketPass, MatchRow, Pass, ServersLive } from "../api/client";
import { makePass } from "../test-helpers";
import { Rotation } from "./Rotation";

function showing(onPassChange: ReturnType<typeof vi.fn>): string {
  return (onPassChange.mock.lastCall?.[0] as Pass | undefined)?.slide ?? "";
}

function rotation(passes: Pass[], onPassChange: (pass: Pass) => void) {
  return (
    <Rotation
      passes={passes}
      showProgress={false}
      frozen={false}
      empty={<p>nothing</p>}
      onPassChange={onPassChange}
    />
  );
}

async function wait(ms: number) {
  await act(() => vi.advanceTimersByTimeAsync(ms));
}

function match(id: number): MatchRow {
  return {
    id, team1: `ALPHA-${id}`, team2: `BETA-${id}`, score1: 0, score2: 0,
    start_local: "20:00", round: "Round 1", status: "live",
  };
}

/** Live data as an upstream might garble it, which no type describes. */
const garbled = (live: unknown) => live as ServersLive;

describe("Rotation", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("shows each pass for its own duration", async () => {
    const onPassChange = vi.fn();
    const passes = [
      makePass("a", { duration_ms: 5000 }),
      makePass("b", { duration_ms: 9000 }),
      makePass("c", { duration_ms: 5000 }),
    ];
    render(rotation(passes, onPassChange));
    await wait(0);
    expect(showing(onPassChange)).toBe("a");
    await wait(4999);
    expect(showing(onPassChange)).toBe("a");
    await wait(1);
    expect(showing(onPassChange)).toBe("b");
    await wait(8999);
    expect(showing(onPassChange)).toBe("b");
    await wait(1);
    expect(showing(onPassChange)).toBe("c");
  });

  it("applies durations and passes that changed after the page loaded", async () => {
    const onPassChange = vi.fn();
    const first = [makePass("a"), makePass("b")];
    const view = render(rotation(first, onPassChange));
    await wait(0);

    // A phase change: the second pass got longer and a third one joined. These used to
    // be ignored until the page was reloaded, and the new pass flashed by.
    const second = [
      makePass("a"),
      makePass("b", { duration_ms: 20_000 }),
      makePass("c", { duration_ms: 7000 }),
    ];
    view.rerender(rotation(second, onPassChange));
    await wait(5000);
    expect(showing(onPassChange)).toBe("b");
    await wait(19_999);
    expect(showing(onPassChange)).toBe("b");
    await wait(1);
    expect(showing(onPassChange)).toBe("c");
    await wait(6999);
    expect(showing(onPassChange)).toBe("c");
    await wait(1);
    expect(showing(onPassChange)).toBe("a");
  });

  it("does not start a pass over when a poll brings the same passes again", async () => {
    const onPassChange = vi.fn();
    const view = render(rotation([makePass("a"), makePass("b")], onPassChange));
    await wait(3000);
    // Every answer is a new list of new objects, and arrives more often than a slide ends.
    view.rerender(rotation([makePass("a"), makePass("b")], onPassChange));
    await wait(1999);
    expect(showing(onPassChange)).toBe("a");
    await wait(1);
    expect(showing(onPassChange)).toBe("b");
  });

  it("restarts timing and progress only for changed durations and visible keys", async () => {
    const changed = vi.fn();
    const deck = (ms: number, title: string) => {
      const first = makePass("a", { duration_ms: ms });
      first.content.title.hu = title;
      return <Rotation passes={[first, makePass("b")]} onPassChange={changed}
        frozen={false} showProgress empty={null} />;
    };
    const progress = () => document.querySelector<HTMLElement>('[data-chrome="progress"] > div')!;
    const view = render(deck(5000, "Original"));
    await wait(3000);
    const initial = progress();
    view.rerender(deck(5000, "Updated"));
    expect(screen.getByText("Updated")).toBeInTheDocument();
    expect(progress()).toBe(initial);
    view.rerender(deck(7000, "Updated"));
    const restarted = progress();
    expect(restarted).not.toBe(initial);
    expect(restarted.style.animation).toContain("signage-progress");
    await wait(6999);
    expect(showing(changed)).toBe("a");
    await wait(1);
    expect(showing(changed)).toBe("b");
    expect(progress()).not.toBe(restarted);
  });

  it("keeps the active key after reordering and falls back after removal", async () => {
    const changed = vi.fn();
    const a = makePass("a"), b = makePass("b"), c = makePass("c");
    const view = render(rotation([a, b, c], changed));
    await wait(5000);
    expect(showing(changed)).toBe("b");
    view.rerender(rotation([c, a, b], changed));
    await wait(0);
    expect(showing(changed)).toBe("b");
    view.rerender(rotation([c, a], changed));
    await wait(0);
    expect(["a", "c"]).toContain(showing(changed));
    expect(screen.queryByText("Cím b")).not.toBeInTheDocument();
  });

  it("shows all four live matches within one cycle without a poll restarting the pages", async () => {
    const page = (number: number, ids: [number, number]) => makePass("tournament_live", {
      key: `tournament_live:hu:page-${number}`,
      source: "live:bracket",
      layout: "tournament",
      duration_ms: 5000,
      live: {
        live: ids.map(match),
        live_page: { number, count: 2, first: ids[0], last: ids[1], total: 4 },
        upcoming: [], results: [], stale: false,
      },
    });
    const pages = () => [page(1, [1, 2]), page(2, [3, 4])];
    const onPassChange = vi.fn();
    const view = render(rotation(pages(), onPassChange));
    const currentPage = () => (onPassChange.mock.lastCall?.[0] as Pass).key;
    await wait(0);
    expect(currentPage()).toBe("tournament_live:hu:page-1");
    expect(screen.getAllByLabelText("Élő meccsek oldala")).toHaveLength(1);
    expect(screen.getByText("1-2 / 4")).toBeInTheDocument();
    await wait(3000);
    view.rerender(rotation(pages(), onPassChange));
    await wait(2000);
    expect(currentPage()).toBe("tournament_live:hu:page-2");
    expect(screen.getByText("3-4 / 4")).toBeInTheDocument();
    await wait(5000);
    expect(currentPage()).toBe("tournament_live:hu:page-1");
    const seen = new Set(onPassChange.mock.calls.flatMap((call) => {
      const pass = call[0] as LiveBracketPass;
      return (pass.live?.live ?? []).map((row) => row.id);
    }));
    expect([...seen].sort()).toEqual([1, 2, 3, 4]);
  });

  it("stays on a single pass and on a preview", async () => {
    const onPassChange = vi.fn();
    render(rotation([makePass("only")], onPassChange));
    await wait(60_000);
    expect(showing(onPassChange)).toBe("only");

    const frozen = vi.fn();
    render(
      <Rotation
        passes={[makePass("a"), makePass("b")]}
        showProgress={false}
        frozen
        empty={null}
        onPassChange={frozen}
      />,
    );
    await wait(60_000);
    expect(showing(frozen)).toBe("a");
  });

  it("leaves out a pass that cannot be drawn instead of going dark", async () => {
    const errors = vi.spyOn(console, "error").mockImplementation(() => {});
    const onPassChange = vi.fn();
    // Live data is whatever the upstream sent. This is not a list of servers.
    const broken = makePass("servers", {
      source: "live:projectile", layout: "servers", live: garbled({ servers: "none" }),
    });
    const view = render(rotation([makePass("a"), broken, makePass("c")], onPassChange));
    await wait(0);

    expect(screen.getByRole("heading", { name: "Cím a" })).toBeInTheDocument();
    // Inactive passes stay unmounted so hidden stream thumbnails do not poll in the background.
    expect(screen.queryByRole("heading", { name: "Cím c" })).toBeNull();
    await wait(5000);
    // Advancing to the broken pass catches the error and skips straight to the next valid pass.
    expect(document.querySelector('[data-slide="servers"]')).toBeNull();
    expect(errors).toHaveBeenCalled();
    expect(showing(onPassChange)).toBe("c");
    expect(screen.getByRole("heading", { name: "Cím c" })).toBeInTheDocument();

    // The same answer again does not bring it back. A new one is another try.
    view.rerender(rotation([makePass("a"), broken, makePass("c")], onPassChange));
    await wait(0);
    expect(document.querySelector('[data-slide="servers"]')).toBeNull();
    const mended = makePass("servers", {
      source: "live:projectile", layout: "servers", live: { servers: [], stale: false },
    });
    view.rerender(rotation([makePass("a"), mended, makePass("c")], onPassChange));
    await wait(5000);
    expect(showing(onPassChange)).toBe("a");
    await wait(5000);
    expect(showing(onPassChange)).toBe("servers");
    expect(document.querySelector('[data-slide="servers"]')).not.toBeNull();
  });

  it("unmounts inactive passes so hidden stream thumbnails are not mounted", async () => {
    const onPassChange = vi.fn();
    const streamPass = makePass("streams_live", {
      source: "live:streams",
      layout: "streams",
      live: {
        live: [
          {
            id: "s1",
            name: "Main",
            audio_only: false,
            thumbnail_url: "/api/v1/display/thumbnails/s1/?v=1",
            watch_url: "",
          },
        ],
        source_status: "fresh",
        stale: false,
      },
    });
    render(rotation([makePass("a"), streamPass], onPassChange));
    await wait(0);
    expect(document.querySelector("img")).toBeNull();
    await wait(5000);
    expect(document.querySelector("img")).not.toBeNull();
  });

  it("shows the empty state when no pass is left", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const broken = makePass("servers", {
      source: "live:projectile", layout: "servers", live: garbled({ servers: 5 }),
    });
    render(rotation([broken], vi.fn()));
    await wait(0);
    expect(screen.getByText("nothing")).toBeInTheDocument();
  });
});
