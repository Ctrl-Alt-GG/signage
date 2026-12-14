import { useCallback, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useParams, useSearchParams } from "react-router";
import { useInterval } from "usehooks-ts";

import {
  ApiError,
  fetchBundle,
  isSettled,
  makeClient,
  type Announcement,
  type Bundle,
  type Pass,
  type PassLang,
} from "./api/client";
import { AnnouncementBar, OfflineNote, Takeover, TopRight } from "./components/Chrome";
import { Rotation } from "./components/Rotation";
import { Stage } from "./components/Stage";
import { announcementDisplay } from "./lib/announcements";
import { serverNow } from "./lib/clock";
import { UI } from "./lib/i18n";
import { CompactSlide, DEFAULT_STAGE, rotationHeight } from "./lib/stage";
import { useFreshPage } from "./lib/reload";

const OFFLINE_AFTER_MS = 60_000;
// This long after the screen should have had a newer answer, what the live slides say can
// no longer be true: the schedule's "now", the match being played. They leave the rotation
// until an answer comes, whether the requests since have failed or are still waiting.
const LIVE_DATA_EXPIRES_AFTER_MS = 5 * 60_000;
// Matches COUNTDOWN_LIVE_GRACE in src/signage/rendering/bundle.py so offline kiosks also
// retire the countdown slide cleanly 15 minutes after doors open.
const COUNTDOWN_LIVE_GRACE_MS = 15 * 60_000;

const PREVIEW_BAR: Announcement = {
  id: "preview-bar",
  level: "info",
  takeover: false,
  text: {
    hu: "Példa értesítési sáv az előnézethez",
    en: "Sample notice bar for slide preview",
  },
  ends_at: null,
};

/** How often the screen asks for its bundle, as the admin sets it for the screen. */
function refreshMs(bundle: Bundle | undefined): number {
  return (bundle?.screen.refresh_seconds ?? 20) * 1000;
}

/** Two lines in the middle of the screen for the states that have no slides to show. */
function Notice({ hu, en, detail }: { hu: string; en: string; detail?: string }) {
  return (
    <div
      className="flex h-full w-full flex-col justify-end gap-1 pb-6 text-[30px] text-ink-muted"
      data-testid="empty"
    >
      <span>
        {hu}
        {detail ? `: ${detail}` : ""}
      </span>
      <span className="text-[0.72em]">{en}</span>
    </div>
  );
}

export function App({ apiBase, fallbackScreen = "main" }: { apiBase: string; fallbackScreen?: string }) {
  const { slug } = useParams();
  const [search] = useSearchParams();
  const screen = slug ?? fallbackScreen;
  const preview = search.get("preview") ?? undefined;
  const previewLang = search.get("lang") ?? undefined;
  const phase = search.get("phase") ?? undefined;
  const previewWithBar = Boolean(preview) && search.get("bar") === "1";
  const client = useMemo(() => makeClient(window.location.origin), []);
  const [currentLang, setCurrentLang] = useState<PassLang>("hu");
  const [, setTick] = useState(0);

  const query = useQuery({
    queryKey: ["bundle", screen, preview ?? "", previewLang ?? "", phase ?? ""],
    queryFn: ({ signal }) => fetchBundle(client, screen, { preview, lang: previewLang, phase }, signal),
    refetchInterval: (q) => refreshMs(q.state.data),
    refetchIntervalInBackground: true,
    placeholderData: (previous) => previous,
    // An answer that will not change is not asked for again at once. The interval above
    // still asks, so a screen that is enabled later comes up by itself.
    retry: (failures, error) => !isSettled(error) && failures < 3,
  });

  // Re-render now and then for what depends on the time alone: going offline, an
  // announcement reaching its end, or a countdown finishing while offline.
  useInterval(() => setTick((n) => n + 1), 5_000);
  useFreshPage(!preview);

  const onPassChange = useCallback((pass: Pass) => setCurrentLang(pass.lang), []);

  const refused = query.error instanceof ApiError ? query.error.status : null;
  // A screen that is gone or turned off shows nothing of what it showed before.
  const withdrawn = refused === 404 || refused === 410;
  const bundle = withdrawn ? undefined : query.data;
  const sinceAnswer = Date.now() - query.dataUpdatedAt;
  // The server does not answer: the last request ended in failure, the current one has
  // failed at least once, or the browser holds requests back because it is offline.
  const failing = query.isError || query.failureCount > 0 || query.fetchStatus === "paused";
  const offline = failing && sinceAnswer > OFFLINE_AFTER_MS;
  const showOffline = offline && refused === null;
  const liveDataExpired = sinceAnswer > refreshMs(query.data) + LIVE_DATA_EXPIRES_AFTER_MS;

  const nowMs = serverNow();
  // An announcement leaves the screen when it ends, not when the next answer says so.
  const activeAnnouncements = (bundle?.announcements ?? []).filter(
    (announcement) => !announcement.ends_at || Date.parse(announcement.ends_at) > nowMs,
  );
  const announcements =
    previewWithBar && bundle?.preview && activeAnnouncements.length === 0
      ? [PREVIEW_BAR]
      : activeAnnouncements;
  const { takeover, bars } = announcementDisplay(announcements);
  const allPasses = bundle?.passes;
  const passes = useMemo(
    () =>
      (allPasses ?? []).filter((pass) => {
        if (pass.source === "live:clock") {
          const target = pass.live?.target ? Date.parse(pass.live.target) : Number.NaN;
          if (!preview && Number.isFinite(target) && nowMs >= target + COUNTDOWN_LIVE_GRACE_MS) {
            return false;
          }
          return true;
        }
        return !liveDataExpired || !pass.source.startsWith("live:");
      }),
    [allPasses, liveDataExpired, nowMs, preview],
  );
  const backgroundUrl = query.data?.stage.background_url ?? `${apiBase}display/background.svg`;
  const nothing = bundle ? <Notice hu={UI.hu.nothing} en={UI.en.nothing} /> : null;

  const height = rotationHeight(bundle?.stage, bars.length > 0);
  let content;
  if (refused === 404) {
    // The address names a screen the admin does not have.
    content = <Notice hu={UI.hu.unknownScreen} en={UI.en.unknownScreen} detail={screen} />;
  } else if (refused === 410) {
    // The screen is turned off in the admin: the room sees the background alone.
    content = null;
  } else if (refused === 403 && preview) {
    content = <Notice hu={UI.hu.previewNeedsLogin} en={UI.en.previewNeedsLogin} />;
  } else if (takeover) {
    content = <Takeover announcement={takeover} />;
  } else {
    content = (
      <Rotation
        passes={passes}
        showProgress={Boolean(bundle?.screen.show_progress) && !preview}
        frozen={Boolean(preview) && passes.length <= 1}
        empty={nothing}
        onPassChange={onPassChange}
      />
    );
  }

  return (
    <Stage backgroundUrl={backgroundUrl} stage={query.data?.stage}>
      <OfflineNote visible={showOffline} />
      {bundle ? (
        <TopRight
          offline={showOffline}
          showClock={bundle.screen.show_clock}
          timeZone={bundle.clock.timezone}
          lang={takeover ? "both" : currentLang}
        />
      ) : null}
      <div
        className="absolute left-0 top-0 w-full"
        style={{ height }}
        data-rotation-area
      >
        <CompactSlide value={height < DEFAULT_STAGE.safe.height}>{content}</CompactSlide>
      </div>
      {bars.length > 0 ? <AnnouncementBar key={bars[0]?.level} announcements={bars} /> : null}
    </Stage>
  );
}
