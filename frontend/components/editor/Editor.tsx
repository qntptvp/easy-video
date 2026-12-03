"use client";

import {
  ArrowLeft,
  ArrowRightToLine,
  Captions,
  Copy,
  Download,
  Expand,
  FileText,
  FolderOpen,
  Bot,
  X,
  Keyboard,
  LayoutTemplate,
  PanelRight,
  Maximize,
  Minimize,
  Minus,
  Music,
  PictureInPicture2,
  Plus,
  Redo2,
  Scissors,
  Shrink,
  Smartphone,
  Sparkles,
  Trash,
  Type,
  Undo2,
  WandSparkles,
} from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import AssetPanel from "./AssetPanel";
import CaptionOverlay from "./CaptionOverlay";
import CaptionsPanel from "./CaptionsPanel";
import AudioSearchPanel from "./AudioSearchPanel";
import EffectsPanel from "./EffectsPanel";
import FillerCutBar from "./FillerCutBar";
import MultiClipPanel from "./MultiClipPanel";
import NarrateBar, { type Narration, type TTSStatus, type Voice } from "./NarrateBar";
import AgentChat from "@/components/AgentChat";
import YouTubeUploadDialog from "@/components/YouTubeUploadDialog";
import { systemHealthy } from "@/components/SystemPanel";
import Inspector, { type Selection } from "./Inspector";
import OverlayLayer from "./OverlayLayer";
import PreviewFrame from "./PreviewFrame";
import RenderPanel from "./RenderPanel";
import SilenceCutBar from "./SilenceCutBar";
import Splitter from "./Splitter";
import TimelineView, { HEAD_W, type ClipAnalysis, type CtxTarget, type DropTarget } from "./TimelineView";
import TitlesPanel, { TitleOverlay, type PlacedTitle } from "./TitlesPanel";
import TranscriptPanel, { type TranscriptSource } from "./TranscriptPanel";
import VersionHistory from "./VersionHistory";

import {
  api,
  errorMessage,
  proxyUrl,
  thumbSheetUrl,
  type Asset,
  type Job,
  type Operation,
  type Project,
  type Schemas,
  type Timeline,
  type TimelineState,
} from "@/lib/api";
import { AudioTracksPlayer } from "@/lib/audio-tracks-player";
import {
  clampLayout,
  DEFAULT_LAYOUT,
  gridTemplates,
  defaultTimelineHeight,
  LAYOUT_PRESETS,
  parseLayout,
  presetLayout,
  railClick,
  savedTimelineHeight,
  STORAGE_KEY,
  type Layout,
  type LeftTab,
} from "@/lib/layout";
import { BrollPlayer } from "@/lib/broll-player";
import { spokenWords } from "@/lib/caption-words";
import { PreviewPlayer } from "@/lib/preview-player";
import {
  captionAt,
  clamp,
  clampZoom,
  clipAt,
  fitZoom,
  formatMs,
  frameMs,
  itemStart,
  placeCaptions,
  placeClips,
  sliderToZoom,
  timelineSpeech,
  timelineTranscript,
  type TranscriptSegmentLike,
  ZOOM_STEP,
  zoomToSlider,
} from "@/lib/timeline-math";
import { isTerminal, useJobEvents } from "@/lib/use-job-events";
import { onHead, useTimelineEvents, type HeadEvent } from "@/lib/use-timeline-events";

import ContextMenu, { type ContextItem } from "@/components/ui/ContextMenu";
import IconButton from "@/components/ui/IconButton";
import Menu, { MenuItem } from "@/components/ui/Menu";
import { ASSET_DRAG, framePoint, isAssetDrag } from "@/lib/dnd";

/** Listed behind the keyboard button in the top bar (editor-ui: not written across the bar). */
const SHORTCUTS: [string, string][] = [
  ["Space", "Phát / dừng"],
  ["S", "Tách clip tại playhead"],
  ["I / O", "Đánh dấu vào / ra"],
  ["X", "Cắt vùng đánh dấu"],
  ["Delete", "Xoá thứ đang chọn (hoặc vùng đánh dấu)"],
  ["Esc", "Bỏ chọn, bỏ đánh dấu"],
  ["Ctrl+bấm", "Chọn thêm / bớt một clip"],
  ["Shift+bấm", "Chọn liền một dãy clip"],
  ["← / →", "Lùi / tới 1 khung hình (Shift: 1 giây)"],
  ["- / =", "Thu nhỏ / phóng to timeline"],
  ["Ctrl+Z", "Hoàn tác"],
  ["Ctrl+Shift+Z", "Làm lại"],
];

/** The left icon rail: each icon opens its panel in the left column (editor-ui: things to add). */
const RAIL: { tab: LeftTab; label: string; icon: React.ReactNode }[] = [
  { tab: "library", label: "Thư viện", icon: <FolderOpen size={18} aria-hidden="true" /> },
  { tab: "transcript", label: "Sửa theo lời", icon: <FileText size={18} aria-hidden="true" /> },
  { tab: "captions", label: "Phụ đề", icon: <Captions size={18} aria-hidden="true" /> },
  { tab: "titles", label: "Chữ", icon: <Type size={18} aria-hidden="true" /> },
  { tab: "effects", label: "Hiệu ứng", icon: <Sparkles size={18} aria-hidden="true" /> },
  { tab: "audio", label: "Âm thanh miễn phí", icon: <Music size={18} aria-hidden="true" /> },
];

type ToastAction = { label: string; run: () => void };
type Toast = { kind: "error" | "info"; text: string; action?: ToastAction } | null;
const OVERLAY_TRACK = "Lớp phủ";
type AssetTranscript = { segments: TranscriptSegmentLike[]; language: string | null; model: string };

const VOICE_KEY = "easyvideo.voice"; // the chosen TTS voice (per browser)
/** Enter full screen with `el`, or leave it (null). The browser may refuse (no user gesture). */
function toggleFullscreen(el: Element | null): void {
  const p = el ? el.requestFullscreen?.() : document.exitFullscreen?.();
  void p?.catch(() => undefined);
}

const SAFE_KEY = "easyvideo.safearea"; // show where Shorts buttons and captions cover the picture
const LOCK_KEY = "easyvideo.lockOrder"; // main-track clip order locked against drags ("0" = unlocked)

export default function Editor({ projectId }: { projectId: string }) {
  const [project, setProject] = useState<Project | null>(null);
  const [profile, setProfile] = useState<{ name: string; default_voice_id: string | null } | null>(null);
  const [state, setState] = useState<TimelineState | null>(null);
  const [assets, setAssets] = useState<Asset[]>([]);
  const [jobs, setJobs] = useState<Map<string, Job>>(new Map());
  const [playhead, setPlayhead] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedItemId, setSelectedItemId] = useState<string | null>(null);
  const [markIn, setMarkIn] = useState<number | null>(null);
  const [markOut, setMarkOut] = useState<number | null>(null);
  const [pxPerSec, setPxPerSec] = useState(60);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<Toast>(null);
  const [analyses, setAnalyses] = useState<Map<string, ClipAnalysis>>(new Map());
  const [silenceOpen, setSilenceOpen] = useState(false);
  const [fillerOpen, setFillerOpen] = useState(false);
  const [narrateOpen, setNarrateOpen] = useState(false);
  const [chatOpen, setChatOpen] = useState(false); // the right panel shows the assistant chat
  const [ytRender, setYtRender] = useState<string | null>(null); // render job whose upload draft is open
  const [orderLocked, setOrderLocked] = useState(true);
  const [tts, setTts] = useState<TTSStatus | null>(null);
  const [voices, setVoices] = useState<Voice[]>([]);
  const [voiceId, setVoiceIdState] = useState<string | null>(null);
  const [narration, setNarration] = useState<Narration | null>(null);
  const [healthy, setHealthy] = useState<boolean | null>(null); // all services running?
  const [previewCuts, setPreviewCuts] = useState<{ start_ms: number; end_ms: number }[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [transcripts, setTranscripts] = useState<Map<string, AssetTranscript | null>>(new Map());
  const [selectedTitleId, setSelectedTitleId] = useState<string | null>(null);
  const [selectedCaptionId, setSelectedCaptionId] = useState<string | null>(null);
  // several main-track clips (Ctrl/Shift+click); with 2 or more the right panel acts on all
  const [clipIds, setClipIds] = useState<string[]>([]);
  const timelineRef = useRef<Timeline | undefined>(undefined);
  const selectedIdRef = useRef<string | null>(null);
  // a single selection across the editor (clip, track item, caption or text): Delete acts on it
  const clearSelection = useCallback(() => {
    setSelectedId(null);
    setClipIds([]);
    setSelectedItemId(null);
    setSelectedCaptionId(null);
    setSelectedTitleId(null);
  }, []);
  const selectClip = useCallback(
    (id: string | null, mod?: "toggle" | "range") => {
      if (!id || !mod) {
        clearSelection();
        setSelectedId(id);
        return;
      }
      setSelectedItemId(null);
      setSelectedCaptionId(null);
      setSelectedTitleId(null);
      const order = (timelineRef.current?.main.clips ?? []).map((c) => c.id);
      setClipIds((cur) => {
        const base = cur.length ? cur : selectedIdRef.current ? [selectedIdRef.current] : [];
        let next: string[];
        if (mod === "toggle") {
          next = base.includes(id) ? base.filter((x) => x !== id) : [...base, id];
        } else {
          // Shift: everything between the clip selected first and this one
          const a = order.indexOf(selectedIdRef.current ?? base[0] ?? id);
          const b = order.indexOf(id);
          next = order.slice(Math.min(a, b), Math.max(a, b) + 1);
        }
        return order.filter((x) => next.includes(x)); // in timeline order
      });
      if (mod === "toggle" || !selectedIdRef.current) setSelectedId(id);
    },
    [clearSelection],
  );
  const selectItem = useCallback(
    (id: string | null) => {
      clearSelection();
      setSelectedItemId(id);
    },
    [clearSelection],
  );
  const selectCaption = useCallback(
    (id: string | null) => {
      clearSelection();
      setSelectedCaptionId(id);
    },
    [clearSelection],
  );
  const selectTitle = useCallback(
    (id: string | null) => {
      clearSelection();
      setSelectedTitleId(id);
    },
    [clearSelection],
  );

  // ------------------------------------------------------------ preview guides (per browser)
  const [safeArea, setSafeArea] = useState(false);
  useEffect(() => {
    // read after mount: localStorage does not exist during server rendering
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setSafeArea(window.localStorage.getItem(SAFE_KEY) === "1");
  }, []);
  const toggleSafeArea = useCallback(() => {
    setSafeArea((v) => {
      try {
        window.localStorage.setItem(SAFE_KEY, v ? "0" : "1");
      } catch {
        // not remembered
      }
      return !v;
    });
  }, []);
  const stageRef = useRef<HTMLElement>(null);
  // the full-screen button turns into "exit" in the same place (the play bar is shown full screen)
  const [fullscreen, setFullscreen] = useState(false);
  const [appFull, setAppFull] = useState(false); // the whole editor full screen (the F11 button)
  useEffect(() => {
    const on = () => {
      setFullscreen(document.fullscreenElement === stageRef.current && !!stageRef.current);
      setAppFull(document.fullscreenElement === document.documentElement);
    };
    document.addEventListener("fullscreenchange", on);
    return () => document.removeEventListener("fullscreenchange", on);
  }, []);

  // ------------------------------------------------------------ panel sizes (per browser)
  const [layout, setLayout] = useState<Layout>(DEFAULT_LAYOUT);
  const dragBase = useRef<Layout>(DEFAULT_LAYOUT);
  const fit = useCallback((l: Layout) => clampLayout(l, window.innerWidth, window.innerHeight), []);
  const saveLayout = useCallback((l: Layout) => {
    try {
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(l));
    } catch {
      // storage unavailable (private mode): sizes just are not remembered
    }
  }, []);
  useEffect(() => {
    let saved: string | null = null;
    try {
      saved = window.localStorage.getItem(STORAGE_KEY);
    } catch {
      // ignore
    }
    // read after mount: localStorage does not exist during server rendering
    const l = parseLayout(saved);
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setLayout(fit({ ...l, tlH: savedTimelineHeight(l, window.innerHeight) }));
    const onResize = () => setLayout((l) => fit(l));
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, [fit]);
  const updateLayout = useCallback(
    (patch: Partial<Layout>, persist = true) =>
      setLayout((l) => {
        const next = fit({ ...l, ...patch });
        if (persist) saveLayout(next);
        return next;
      }),
    [fit, saveLayout],
  );
  const grid = gridTemplates(layout);

  const videoA = useRef<HTMLVideoElement>(null);
  const videoB = useRef<HTMLVideoElement>(null);
  const videoBroll = useRef<HTMLVideoElement>(null);
  const imgBroll = useRef<HTMLImageElement>(null);
  const mainVideos = useMemo(() => [videoA, videoB], []);
  const router = useRouter();
  const playerRef = useRef<PreviewPlayer | null>(null);

  const notify = useCallback((text: string, kind: "error" | "info" = "error", action?: ToastAction) => {
    setToast({ kind, text, action });
    window.setTimeout(() => setToast((t) => (t?.text === text ? null : t)), action ? 12000 : 6000);
  }, []);

  // ------------------------------------------------------------ loading

  // fetchers return data only; state is set in .then callbacks
  const fetchTimeline = useCallback(
    () => api.GET("/api/projects/{project_id}/timeline", { params: { path: { project_id: projectId } } }),
    [projectId],
  );
  const fetchJobs = useCallback(
    () =>
      Promise.all([
        api.GET("/api/jobs", { params: { query: { project_id: projectId, kind: "render", limit: 20 } } }),
        api.GET("/api/jobs", { params: { query: { kind: "ingest_asset", limit: 100 } } }),
        api.GET("/api/jobs", { params: { query: { kind: "analyze_asset", limit: 100 } } }),
        api.GET("/api/jobs", { params: { query: { kind: "transcribe_asset", limit: 100 } } }),
        api.GET("/api/jobs", { params: { query: { project_id: projectId, kind: "narrate", limit: 5 } } }),
      ]).then(
        ([mine, ingest, analyze, transcribe, narrate]) =>
          new Map(
            [
              ...(ingest.data ?? []),
              ...(analyze.data ?? []),
              ...(transcribe.data ?? []),
              ...(mine.data ?? []),
              ...(narrate.data ?? []),
            ].map((j) => [j.id, j]),
          ),
      ),
    [projectId],
  );

  const fetchAnalysis = useCallback(
    (assetId: string) =>
      api
        .GET("/api/assets/{asset_id}/analysis", { params: { path: { asset_id: assetId } } })
        .then(({ data }): [string, ClipAnalysis] | null =>
          data
            ? [
                assetId,
                {
                  speech: data.speech?.segments as [number, number][] | undefined,
                  scenes: data.scenes?.cuts_ms,
                  thumbs: data.thumbnails ? { sheet: data.thumbnails, url: thumbSheetUrl(assetId) } : undefined,
                },
              ]
            : null,
        ),
    [],
  );

  const fetchTranscript = useCallback(
    (assetId: string) =>
      api
        .GET("/api/assets/{asset_id}/transcript", { params: { path: { asset_id: assetId } } })
        .then(({ data }): [string, AssetTranscript | null] => [
          assetId,
          data?.transcript && data.params
            ? { segments: data.transcript.segments, language: data.transcript.language, model: data.params.model }
            : null,
        ]),
    [],
  );

  const loadTimeline = useCallback(
    () => fetchTimeline().then(({ data, error }) => (data ? setState(data) : setLoadError(errorMessage(error)))),
    [fetchTimeline],
  );
  const loadAssets = useCallback(
    () =>
      api.GET("/api/assets", { params: { query: { hidden: "include" } } }).then(({ data }) => data && setAssets(data)),
    [],
  );
  const loadJobs = useCallback(() => fetchJobs().then(setJobs), [fetchJobs]);
  const loadNarration = useCallback(
    () =>
      api
        .GET("/api/projects/{project_id}/narration", { params: { path: { project_id: projectId } } })
        .then(({ data }) => data && setNarration(data)),
    [projectId],
  );
  const toggleOrderLock = useCallback(
    () =>
      setOrderLocked((v) => {
        try {
          window.localStorage.setItem(LOCK_KEY, v ? "0" : "1");
        } catch {
          // storage unavailable: the choice is just not remembered
        }
        return !v;
      }),
    [],
  );
  const loadVoices = useCallback(() => api.GET("/api/voices").then(({ data }) => data && setVoices(data)), []);
  const setVoiceId = useCallback((id: string | null) => {
    setVoiceIdState(id);
    try {
      if (id) window.localStorage.setItem(VOICE_KEY, id);
      else window.localStorage.removeItem(VOICE_KEY);
    } catch {
      // storage unavailable: the choice is just not remembered
    }
  }, []);
  useEffect(() => {
    let saved: string | null = null;
    try {
      saved = window.localStorage.getItem(VOICE_KEY);
    } catch {
      // ignore
    }
    // read after mount: localStorage does not exist during server rendering
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setVoiceIdState(saved);
    try {
      setOrderLocked(window.localStorage.getItem(LOCK_KEY) !== "0");
    } catch {
      // ignore
    }
    void api.GET("/api/tts/status").then(({ data }) => data && setTts(data));
    void loadVoices();
  }, [loadVoices]);

  useEffect(() => {
    const fail = (e: unknown) => setLoadError(`Không kết nối được API: ${String(e)}`);
    api
      .GET("/api/projects/{project_id}", { params: { path: { project_id: projectId } } })
      .then(({ data, error }) => (data ? setProject(data) : setLoadError(errorMessage(error))), fail);
    fetchTimeline().then(({ data, error }) => (data ? setState(data) : setLoadError(errorMessage(error))), fail);
    api
      .GET("/api/assets", { params: { query: { hidden: "include" } } })
      .then(({ data }) => data && setAssets(data), fail);
    fetchJobs().then(setJobs, fail);
  }, [projectId, fetchTimeline, fetchJobs]);

  useJobEvents(
    useCallback(
      (job: Job) => {
        if ((job.kind === "render" || job.kind === "narrate") && job.project_id !== projectId) return;
        setJobs((m) => new Map(m).set(job.id, job));
        if (job.kind === "ingest_asset" && isTerminal(job)) void loadAssets();
        if (job.kind === "analyze_asset" && job.status === "succeeded" && job.asset_id) {
          void loadAssets(); // poster now available
          void fetchAnalysis(job.asset_id).then((r) => r && setAnalyses((m) => new Map(m).set(r[0], r[1])));
        }
        if (job.kind === "narrate" && isTerminal(job)) {
          void loadNarration();
          if (job.status === "succeeded" && job.result) {
            const r = job.result as { placed: number; squeezed: number; too_long: unknown[]; skipped: unknown[] };
            const extra = [
              r.squeezed ? `${r.squeezed} câu đọc nhanh hơn chút cho vừa` : "",
              r.too_long.length ? `${r.too_long.length} câu dài quá, chưa đặt (rút gọn chữ rồi đọc lại)` : "",
              r.skipped.length ? `${r.skipped.length} câu bị sửa trong lúc đọc` : "",
            ].filter(Boolean);
            notify(
              `Đã đọc ${r.placed} câu vào track Lời đọc${extra.length ? ": " + extra.join(", ") : ""}. Ctrl+Z để bỏ cả lượt.`,
              r.too_long.length ? "error" : "info",
            );
          } else if (job.status === "failed") notify(`Đọc phụ đề lỗi: ${job.error ?? ""}`);
        }
        if (job.kind === "transcribe_asset" && job.status === "succeeded" && job.asset_id) {
          void loadAssets();
          void fetchTranscript(job.asset_id).then(([id, t]) => setTranscripts((m) => new Map(m).set(id, t)));
        }
      },
      [projectId, loadAssets, fetchAnalysis, fetchTranscript, loadNarration, notify],
    ),
  );

  // ------------------------------------------------------------ derived

  const timeline = state?.timeline;
  useEffect(() => {
    timelineRef.current = timeline;
    selectedIdRef.current = selectedId;
  });
  const placed = useMemo(() => placeClips(timeline?.main.clips ?? []), [timeline]);
  const duration = state?.duration_ms ?? 0;
  const assetMap = useMemo(() => new Map(assets.map((a) => [a.id, a])), [assets]);
  const usedAssetIds = useMemo(() => new Set(Object.keys(timeline?.assets ?? {})), [timeline]);
  const selectedClipSet = useMemo(() => new Set(clipIds.length > 1 ? clipIds : []), [clipIds]);
  // clips that no longer exist (deleted, undone) leave the selection
  const clipKey = (timeline?.main.clips ?? []).map((c) => c.id).join(",");
  useEffect(() => {
    const ids = new Set(clipKey.split(","));
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setClipIds((cur) => (cur.every((x) => ids.has(x)) ? cur : cur.filter((x) => ids.has(x))));
  }, [clipKey]);
  const selected = placed.find((p) => p.clip.id === selectedId);
  const placedCaptions = useMemo(() => placeCaptions(timeline?.captions?.items ?? [], placed), [timeline, placed]);
  const shownCaption = captionAt(placedCaptions, playhead);
  // text elements that cross the frame edge (the backend checks after every edit)
  const layoutWarnings = useMemo(() => new Map((state?.warnings ?? []).map((w) => [w.target_id, w.message])), [state]);
  const placedTitles: PlacedTitle[] = useMemo(
    () => placeCaptions(timeline?.titles ?? [], placed).map((p) => ({ title: p.caption, start: p.start, end: p.end })),
    [timeline, placed],
  );
  // how the picture fills the output frame (same as the render; frame_x of the clip under the playhead)
  const outFit = timeline?.output.fit ?? "contain";
  const frameX = clipAt(placed, playhead)?.clip.frame_x ?? 0.5;
  const videoFit: React.CSSProperties =
    outFit === "cover" ? { objectFit: "cover", objectPosition: `${frameX * 100}% 50%` } : { objectFit: "contain" };
  const frame = timeline ? frameMs(timeline.output.fps) : 1000 / 30;

  // analysis (speech/silence, scene cuts) of every asset used in the timeline
  const assetKey = Object.keys(timeline?.assets ?? {})
    .sort()
    .join(",");
  useEffect(() => {
    const ids = assetKey ? assetKey.split(",") : [];
    Promise.all(ids.map(fetchAnalysis)).then((rs) =>
      setAnalyses(new Map(rs.filter((r): r is [string, ClipAnalysis] => r !== null))),
    );
  }, [assetKey, fetchAnalysis]);
  // transcripts of the assets on the main track that have audio
  const spokenKey = [
    ...new Set((timeline?.main.clips ?? []).map((c) => c.asset_id).filter((id) => timeline?.assets?.[id]?.has_audio)),
  ]
    .sort()
    .join(",");
  useEffect(() => {
    const ids = spokenKey ? spokenKey.split(",") : [];
    Promise.all(ids.map(fetchTranscript)).then((rs) => setTranscripts(new Map(rs)));
  }, [spokenKey, fetchTranscript]);
  const transcriptLines = useMemo(
    () => timelineTranscript(placed, (id) => transcripts.get(id)?.segments),
    [placed, transcripts],
  );
  const pendingSpeech = timeline
    ? Object.entries(timeline.assets ?? {})
        .filter(([id, ref]) => ref.has_audio && !analyses.get(id)?.speech)
        .map(([id]) => id)
    : [];

  const latestJobs = useCallback(
    (kind: string) => {
      const m = new Map<string, Job>();
      for (const j of [...jobs.values()].sort((a, b) => a.created_at.localeCompare(b.created_at))) {
        if (j.kind === kind && j.asset_id) m.set(j.asset_id, j);
      }
      return m;
    },
    [jobs],
  );
  const ingestJobs = useMemo(() => latestJobs("ingest_asset"), [latestJobs]);
  const analyzeJobs = useMemo(() => latestJobs("analyze_asset"), [latestJobs]);
  const transcribeJobs = useMemo(() => latestJobs("transcribe_asset"), [latestJobs]);
  const transcriptSources: TranscriptSource[] = (spokenKey ? spokenKey.split(",") : []).map((id) => {
    const t = transcripts.get(id);
    return {
      assetId: id,
      name: assetMap.get(id)?.original_name ?? id,
      language: t === undefined || t === null ? undefined : t.language,
      model: t?.model,
      job: transcribeJobs.get(id),
    };
  });
  const transcribe = useCallback(
    (assetId: string, language: string | null | undefined) =>
      void api
        .POST("/api/assets/{asset_id}/transcribe", {
          params: { path: { asset_id: assetId } },
          // the project's profile decides the language and glossary unless one is forced
          body: language === undefined ? { project_id: projectId } : { language, project_id: projectId },
        })
        .then(({ error }) => (error ? notify(errorMessage(error)) : void loadJobs())),
    [notify, loadJobs, projectId],
  );
  // a warning in the top bar when the API, Postgres or a worker is down (details: home page)
  useEffect(() => {
    const check = () =>
      api.GET("/api/system").then(
        ({ data }) => setHealthy(data ? systemHealthy(data) : false),
        () => setHealthy(false),
      );
    void check();
    const t = window.setInterval(() => void check(), 15000);
    return () => window.clearInterval(t);
  }, []);
  const profileId = project?.profile_id ?? null;
  useEffect(() => {
    if (!profileId) return;
    void api.GET("/api/profiles/{profile_id}", { params: { path: { profile_id: profileId } } }).then(({ data }) => {
      if (!data) return;
      setProfile(data);
      setVoiceIdState((v) => v ?? data.default_voice_id ?? null);
    });
  }, [profileId]);
  const version = state?.version;
  useEffect(() => {
    if (version !== undefined) void loadNarration();
  }, [version, loadNarration]);
  const narrateJob = useMemo(
    () =>
      [...jobs.values()]
        .filter((j) => j.kind === "narrate" && j.project_id === projectId)
        .sort((a, b) => b.created_at.localeCompare(a.created_at))[0],
    [jobs, projectId],
  );
  const startNarrate = useCallback(
    async (body: Schemas["NarrateIn"]) => {
      const { data, error } = await api.POST("/api/projects/{project_id}/narrate", {
        params: { path: { project_id: projectId } },
        body,
      });
      if (!data) return notify(errorMessage(error));
      setJobs((m) => new Map(m).set(data.id, data));
      notify("Đang đọc phụ đề… (chạy trên máy; editor vẫn dùng được)", "info");
    },
    [projectId, notify],
  );
  const renderJobs = useMemo(
    () =>
      [...jobs.values()]
        .filter((j) => j.kind === "render" && j.project_id === projectId)
        .sort((a, b) => b.created_at.localeCompare(a.created_at)),
    [jobs, projectId],
  );
  const rendering = renderJobs.filter((j) => j.status === "queued" || j.status === "running").length;

  // ------------------------------------------------------------ preview

  useEffect(() => {
    if (!videoA.current || !videoB.current) return;
    const player = new PreviewPlayer([videoA.current, videoB.current], proxyUrl, {
      onTime: setPlayhead,
      onPlayingChange: setPlaying,
    });
    playerRef.current = player;
    return () => player.destroy();
  }, []);

  useEffect(() => {
    playerRef.current?.setClips(placed);
  }, [placed]);

  const seek = useCallback((ms: number) => void playerRef.current?.seek(Math.round(ms)), []);

  // audio tracks follow the preview clock
  const audioRef = useRef<AudioTracksPlayer | null>(null);
  const tracks = useMemo(() => timeline?.tracks ?? [], [timeline]);
  const speechTl = useMemo(() => timelineSpeech(placed, (id) => analyses.get(id)?.speech), [placed, analyses]);
  useEffect(() => {
    audioRef.current = new AudioTracksPlayer(proxyUrl);
    return () => audioRef.current?.destroy();
  }, []);
  const assetsRef = useRef(assetMap);
  useEffect(() => {
    assetsRef.current = assetMap;
  }, [assetMap]);
  const startOf = useCallback((item: Parameters<typeof itemStart>[0]) => itemStart(item, placed), [placed]);

  /** The one selected thing, resolved for the properties panel (cheap: no memo needed). */
  const selection = ((): Selection => {
    if (selected) return { kind: "clip", placed: selected };
    if (selectedItemId)
      for (const track of tracks)
        for (const item of track.items ?? [])
          if (item.id === selectedItemId) return { kind: "item", track, item, start: startOf(item) };
    const cap = selectedCaptionId && placedCaptions.find((c) => c.caption.id === selectedCaptionId);
    if (cap) return { kind: "caption", placed: cap };
    const title = selectedTitleId && placedTitles.find((t) => t.title.id === selectedTitleId);
    if (title) return { kind: "title", placed: title };
    return null;
  })();
  const brollRef = useRef<BrollPlayer | null>(null);
  useEffect(() => {
    if (!videoBroll.current) return;
    brollRef.current = new BrollPlayer(videoBroll.current, proxyUrl, imgBroll.current ?? undefined, (id) =>
      Boolean(assetsRef.current.get(id)?.ref?.still),
    );
    return () => brollRef.current?.destroy();
  }, []);
  useEffect(() => {
    audioRef.current?.sync(playhead, playing, tracks, speechTl, startOf);
    brollRef.current?.sync(playhead, playing, tracks, startOf);
  }, [playhead, playing, tracks, speechTl, startOf]);
  // if the video stalls (buffering) the clock stops: hold the music instead of letting it run ahead
  const clockRef = useRef({ playhead, tracks, speechTl, startOf, lastSeen: -1 });
  useEffect(() => {
    clockRef.current = { ...clockRef.current, playhead, tracks, speechTl, startOf };
  }, [playhead, tracks, speechTl, startOf]);
  useEffect(() => {
    if (!playing) return;
    const id = window.setInterval(() => {
      const c = clockRef.current;
      if (c.lastSeen === c.playhead) {
        audioRef.current?.sync(c.playhead, false, c.tracks, c.speechTl, c.startOf);
        brollRef.current?.sync(c.playhead, false, c.tracks, c.startOf);
      }
      c.lastSeen = c.playhead;
    }, 250);
    return () => window.clearInterval(id);
  }, [playing]);

  // ------------------------------------------------------------ editing

  const runState = useCallback(
    async (ops: Operation[], base?: TimelineState): Promise<TimelineState | null> => {
      const cur = base ?? state;
      if (!cur || (busy && !base)) return null;
      setBusy(true);
      try {
        const { data, error, response } = await api.POST("/api/projects/{project_id}/timeline/ops", {
          params: { path: { project_id: projectId } },
          body: { base_version: cur.version, ops },
        });
        if (data) {
          setState(data);
          return data;
        }
        if (response.status === 409) {
          await loadTimeline();
          notify("Timeline vừa bị thay đổi ở nơi khác — đã tải lại, hãy thử lại.", "info");
        } else {
          notify(errorMessage(error));
        }
        return null;
      } finally {
        setBusy(false);
      }
    },
    [state, busy, projectId, loadTimeline, notify],
  );
  const run = useCallback(async (ops: Operation[]) => (await runState(ops)) !== null, [runState]);

  /**
   * Put an asset on a secondary track at the playhead: music (audio), a full-frame cutaway, or an
   * overlay (small, top-right; moved and resized on the preview). Uses the first track of that
   * kind that is free at the playhead, or adds one.
   */
  const addToTrack = useCallback(
    async (
      assetId: string,
      mode: "audio" | "cutaway" | "overlay",
      opts: { atMs?: number; trackId?: string; x?: number; y?: number } = {},
    ) => {
      let cur = state;
      if (!cur) return;
      const kind = mode === "audio" ? "audio" : "video";
      const name = mode === "audio" ? "Nhạc nền" : mode === "overlay" ? OVERLAY_TRACK : "B-roll";
      const at = Math.round(opts.atMs ?? playhead);
      const fits = (st: TimelineState) => {
        const pl = placeClips(st.timeline.main?.clips ?? []);
        return (st.timeline.tracks ?? []).find(
          (t) =>
            (t.kind ?? "audio") === kind &&
            (opts.trackId
              ? t.id === opts.trackId
              : mode === "audio" || (t.name === OVERLAY_TRACK) === (mode === "overlay")) &&
            (t.items ?? []).every((i) => {
              const s0 = itemStart(i, pl);
              return at < s0 || at >= s0 + i.out_ms - i.in_ms;
            }),
        );
      };
      let track = fits(cur);
      if (!track && opts.trackId) {
        notify("Chỗ thả trên làn đó đã có đoạn khác: thả vào chỗ trống, hoặc vào làn khác.");
        return;
      }
      if (!track) {
        cur = await runState([{ op: "add_track", kind, name }]);
        if (!cur) return;
        track = fits(cur);
        if (!track) return;
      }
      const transform =
        mode === "overlay"
          ? { x: opts.x ?? 0.82, y: opts.y ?? 0.2, scale: 0.28, opacity: 1, rotation: 0, flip_h: false, flip_v: false }
          : null;
      await runState([{ op: "add_item", track_id: track.id, asset_id: assetId, at_ms: at, transform }], cur);
    },
    [state, runState, playhead, notify],
  );

  /** A library file dropped on a timeline lane. */
  const dropAsset = useCallback(
    (assetId: string, target: DropTarget, atMs: number) => {
      const a = assetMap.get(assetId)?.ref;
      if (!a) return;
      if (target.kind === "main") {
        if (a.still) void addToTrack(assetId, "overlay", { atMs });
        else if (!a.has_video) void addToTrack(assetId, "audio", { atMs });
        else void run([{ op: "insert_clip", asset_id: assetId, at_ms: Math.round(atMs), volume_db: 0, frame_x: 0.5 }]);
        return;
      }
      const track = tracks.find((t) => t.id === target.trackId);
      if (!track) return;
      if ((track.kind ?? "audio") === "audio") {
        if (a.has_audio) void addToTrack(assetId, "audio", { atMs, trackId: track.id });
        else notify("File này không có tiếng: thả vào làn video hoặc mạch chính.");
      } else if (!a.has_video) {
        notify("File này chỉ có tiếng: thả vào làn nhạc hoặc mạch chính.");
      } else {
        void addToTrack(assetId, track.name === OVERLAY_TRACK ? "overlay" : "cutaway", { atMs, trackId: track.id });
      }
    },
    [assetMap, tracks, addToTrack, run, notify],
  );

  const [ctx, setCtx] = useState<{ x: number; y: number; items: ContextItem[] } | null>(null);
  const closeCtx = useCallback(() => setCtx(null), []);
  const [previewDrop, setPreviewDrop] = useState(false);

  /** Right click on a timeline block or a preview element: its secondary actions. */
  const openContext = (t: CtxTarget, x: number, y: number) => {
    const ic = (node: React.ReactNode) => node;
    const del = (op: Operation): ContextItem => ({
      label: "Xoá",
      icon: ic(<Trash size={14} aria-hidden="true" />),
      danger: true,
      hint: "Delete",
      onSelect: () => void run([op]).then((ok) => ok && clearSelection()),
    });
    const ph = Math.round(playhead);
    let items: ContextItem[] = [];
    if (t.kind === "clip") {
      const pc = placed.find((c) => c.clip.id === t.id);
      if (!pc) return;
      const inside = ph > pc.start && ph < pc.end;
      const src = Math.round(pc.clip.in_ms + (ph - pc.start));
      items = [
        {
          label: "Tách tại playhead",
          icon: <Scissors size={14} aria-hidden="true" />,
          hint: "S",
          disabled: !inside,
          onSelect: () => void run([{ op: "split_clip", at_ms: ph }]),
        },
        {
          label: "Cắt đầu tới playhead",
          disabled: !inside,
          onSelect: () => void run([{ op: "trim_clip", clip_id: t.id, in_ms: src }]),
        },
        {
          label: "Cắt đuôi từ playhead",
          disabled: !inside,
          onSelect: () => void run([{ op: "trim_clip", clip_id: t.id, out_ms: src }]),
        },
        {
          label: "Tạo Short từ clip này",
          icon: <Smartphone size={14} aria-hidden="true" />,
          onSelect: () => void createShort(pc.start, pc.end),
        },
        "separator",
        del({ op: "delete_clip", clip_id: t.id }),
      ];
    } else if (t.kind === "item") {
      const track = tracks.find((tr) => (tr.items ?? []).some((i) => i.id === t.id));
      const item = track?.items?.find((i) => i.id === t.id);
      if (!track || !item) return;
      const video = (track.kind ?? "audio") === "video";
      items = [
        ...(video
          ? [
              {
                label: item.transform ? "Chuyển thành toàn khung" : "Chuyển thành lớp phủ",
                icon: item.transform ? (
                  <Maximize size={14} aria-hidden="true" />
                ) : (
                  <PictureInPicture2 size={14} aria-hidden="true" />
                ),
                onSelect: () =>
                  void run([
                    {
                      op: "set_item_transform",
                      item_id: item.id,
                      transform: item.transform
                        ? null
                        : { x: 0.82, y: 0.2, scale: 0.28, opacity: 1, rotation: 0, flip_h: false, flip_v: false },
                    },
                  ]),
              },
            ]
          : []),
        {
          label: "Dời về playhead",
          icon: <ArrowRightToLine size={14} aria-hidden="true" />,
          onSelect: () => void run([{ op: "move_item", item_id: item.id, at_ms: ph }]),
        },
        "separator",
        del({ op: "delete_item", item_id: item.id }),
      ];
    } else if (t.kind === "caption") {
      const pc = placedCaptions.find((c) => c.caption.id === t.id);
      if (!pc) return;
      const inside = ph > pc.start && ph < pc.start + pc.caption.duration_ms;
      items = [
        {
          label: "Tách câu tại playhead",
          icon: <Scissors size={14} aria-hidden="true" />,
          disabled: !inside,
          onSelect: () => void run([{ op: "split_caption", caption_id: t.id, at_ms: ph }]),
        },
        { label: "Gộp với câu sau", onSelect: () => void run([{ op: "merge_captions", caption_id: t.id }]) },
        "separator",
        del({ op: "delete_caption", caption_id: t.id }),
      ];
    } else {
      const pt = placedTitles.find((x) => x.title.id === t.id);
      if (!pt) return;
      const tt = pt.title;
      items = [
        {
          label: "Nhân đôi (ngay sau chữ này)",
          icon: <Copy size={14} aria-hidden="true" />,
          onSelect: () =>
            void run([
              {
                op: "add_title",
                at_ms: Math.round(pt.end),
                duration_ms: tt.duration_ms,
                template: tt.template,
                text: tt.text,
                subtitle: tt.subtitle ?? null,
                x: tt.x ?? null,
                y: tt.y ?? null,
                rotation: tt.rotation ?? 0,
                size: tt.size ?? null,
              },
            ]),
        },
        {
          label: "Dời về playhead",
          icon: <ArrowRightToLine size={14} aria-hidden="true" />,
          onSelect: () => void run([{ op: "move_title", title_id: t.id, at_ms: ph }]),
        },
        "separator",
        del({ op: "delete_title", title_id: t.id }),
      ];
    }
    setCtx({ x, y, items });
  };

  const undoRedo = useCallback(
    async (which: "undo" | "redo") => {
      if (!state || busy) return;
      setBusy(true);
      try {
        const path =
          which === "undo"
            ? ("/api/projects/{project_id}/timeline/undo" as const)
            : ("/api/projects/{project_id}/timeline/redo" as const);
        const { data, error, response } = await api.POST(path, {
          params: { path: { project_id: projectId } },
          body: { base_version: state.version },
        });
        if (data) setState(data);
        else if (response.status === 409) await loadTimeline();
        else notify(errorMessage(error));
      } finally {
        setBusy(false);
      }
    },
    [state, busy, projectId, loadTimeline, notify],
  );

  // the agent (Claude Code, docs/agent-scope-proposal.md §7) edits through the API: show its
  // versions as they come, with its own summary and a one-click undo
  const maxSeenVersion = useRef(0);
  /** Undo exactly the agent's version `v` (refused, with a message, if something came after). */
  const undoAgentVersion = useCallback(
    async (v: number) => {
      const { data, response } = await api.POST("/api/projects/{project_id}/timeline/undo", {
        params: { path: { project_id: projectId } },
        body: { base_version: v },
      });
      if (data) setState(data);
      else if (response.status === 409) notify("Timeline đã đổi sau lần sửa đó: dùng Ctrl+Z hoặc lịch sử phiên bản.");
    },
    [projectId, notify],
  );
  useTimelineEvents(
    projectId,
    useCallback(
      (ev: HeadEvent) => {
        const r = onHead(state?.version ?? null, maxSeenVersion.current, ev);
        maxSeenVersion.current = r.maxSeen;
        if (r.reload) void loadTimeline();
        if (r.announce)
          notify(`Trợ lý: ${ev.summary ?? "đã sửa timeline"}`, "info", {
            label: "Hoàn tác",
            run: () => void undoAgentVersion(ev.version),
          });
      },
      [state?.version, loadTimeline, notify, undoAgentVersion],
    ),
  );

  const zoomBy = useCallback((factor: number) => setPxPerSec((z) => clampZoom(z * factor)), []);
  const zoomToFit = useCallback(() => {
    const w = (document.querySelector(".tl-scroll")?.clientWidth ?? window.innerWidth) - HEAD_W;
    setPxPerSec(fitZoom(duration, w));
  }, [duration]);

  const hasMark = markIn !== null && markOut !== null && Math.abs(markOut - markIn) >= 1;

  /** New vertical project from timeline range [startMs, endMs); opens it. */
  const createShort = useCallback(
    async (startMs: number, endMs: number) => {
      if (!state || endMs <= startMs) return;
      const { data, error } = await api.POST("/api/projects/{project_id}/shorts", {
        params: { path: { project_id: projectId } },
        body: { version: state.version, start_ms: Math.round(startMs), end_ms: Math.round(endMs) },
      });
      if (!data) return notify(errorMessage(error));
      notify(`Đã tạo "${data.name}" (9:16). Project gốc giữ nguyên.`, "info");
      router.push(`/projects/${data.id}`);
    },
    [state, projectId, notify, router],
  );

  const cutMarked = useCallback(async () => {
    if (markIn === null || markOut === null) return;
    const start = Math.round(clamp(Math.min(markIn, markOut), 0, duration));
    const end = Math.round(clamp(Math.max(markIn, markOut), 0, duration));
    if (end <= start) return;
    if (await run([{ op: "cut_range", start_ms: start, end_ms: end }])) {
      setMarkIn(null);
      setMarkOut(null);
      seek(start);
    }
  }, [markIn, markOut, duration, run, seek]);

  const split = useCallback(() => {
    if (playhead > 0 && playhead < duration) void run([{ op: "split_clip", at_ms: Math.round(playhead) }]);
  }, [playhead, duration, run]);

  /** Delete whatever is selected (clip, track item, caption, text), or cut the marked range. */
  const deleteSelectionOrMark = useCallback(() => {
    if (hasMark) return void cutMarked();
    const ops: Operation[] =
      clipIds.length > 1
        ? clipIds.map((id) => ({ op: "delete_clip", clip_id: id }) as Operation)
        : selectedId
          ? [{ op: "delete_clip", clip_id: selectedId }]
          : selectedItemId
            ? [{ op: "delete_item", item_id: selectedItemId }]
            : selectedCaptionId
              ? [{ op: "delete_caption", caption_id: selectedCaptionId }]
              : selectedTitleId
                ? [{ op: "delete_title", title_id: selectedTitleId }]
                : [];
    if (ops.length) void run(ops).then((ok) => ok && clearSelection());
  }, [
    hasMark,
    cutMarked,
    clipIds,
    selectedId,
    selectedItemId,
    selectedCaptionId,
    selectedTitleId,
    run,
    clearSelection,
  ]);

  // keyboard shortcuts
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (t.tagName === "INPUT" || t.tagName === "SELECT" || t.tagName === "TEXTAREA") return;
      const ctrl = e.ctrlKey || e.metaKey;
      const key = e.key.toLowerCase();
      if (ctrl && key === "z") {
        e.preventDefault();
        void undoRedo(e.shiftKey ? "redo" : "undo");
      } else if (ctrl && key === "y") {
        e.preventDefault();
        void undoRedo("redo");
      } else if (ctrl) {
        return;
      } else if (key === " ") {
        e.preventDefault();
        playerRef.current?.toggle();
      } else if (key === "s") {
        split();
      } else if (key === "i") {
        setMarkIn(playhead);
      } else if (key === "o") {
        setMarkOut(playhead);
      } else if (key === "x") {
        void cutMarked();
      } else if (key === "escape") {
        setMarkIn(null);
        setMarkOut(null);
        clearSelection();
      } else if (key === "delete" || key === "backspace") {
        deleteSelectionOrMark();
      } else if (key === "arrowleft") {
        seek(playhead - (e.shiftKey ? 1000 : frame));
      } else if (key === "arrowright") {
        seek(playhead + (e.shiftKey ? 1000 : frame));
      } else if (key === "=" || key === "+") {
        zoomBy(ZOOM_STEP);
      } else if (key === "-") {
        zoomBy(1 / ZOOM_STEP);
      } else if (key === "home") {
        seek(0);
      } else if (key === "end") {
        seek(duration);
      } else {
        return;
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [undoRedo, split, cutMarked, deleteSelectionOrMark, seek, playhead, frame, duration, zoomBy, clearSelection]);

  // ------------------------------------------------------------ render

  if (loadError) {
    return (
      <main className="page">
        <p className="error">{loadError}</p>
        <Link href="/">← Danh sách project</Link>
      </main>
    );
  }

  return (
    <div className="editor" style={{ gridTemplateColumns: grid.columns, gridTemplateRows: grid.rows }}>
      <header className="editor-head">
        <Link href="/" aria-label="Về danh sách project" title="Về danh sách project" className="head-back">
          <ArrowLeft size={18} aria-hidden="true" />
        </Link>
        <h1>{project?.name ?? "…"}</h1>
        {profile && (
          <Link
            href="/profiles"
            className="muted profile-chip"
            title="Hồ sơ kênh của project: ngôn ngữ, giọng văn, mặc định khi đăng"
          >
            {profile.name}
          </Link>
        )}
        <span className="muted mono">v{state?.version ?? "…"}</span>
        <button disabled={!state?.can_undo || busy} onClick={() => undoRedo("undo")} title="Ctrl+Z">
          <Undo2 size={15} aria-hidden="true" /> Hoàn tác
        </button>
        <button disabled={!state?.can_redo || busy} onClick={() => undoRedo("redo")} title="Ctrl+Shift+Z / Ctrl+Y">
          <Redo2 size={15} aria-hidden="true" /> Làm lại
        </button>
        <span style={{ flex: 1 }} />
        {healthy === false && (
          <Link href="/system" className="sys-warn" title="Xem trạng thái và log ở trang Hệ thống">
            <span className="dot dot-bad" aria-hidden="true" />
            Có dịch vụ không chạy
          </Link>
        )}
        <IconButton
          icon={appFull ? <Shrink size={16} /> : <Expand size={16} />}
          label={appFull ? "Thoát toàn màn hình (như F11)" : "Cả trang dựng toàn màn hình (như F11)"}
          active={appFull}
          onClick={() => toggleFullscreen(appFull ? null : document.documentElement)}
        />
        <Menu
          label="Bố cục: cỡ các khung của trang dựng"
          trigger={<LayoutTemplate size={16} aria-hidden="true" />}
          align="end"
        >
          {(close) => (
            <>
              {LAYOUT_PRESETS.map((x) => (
                <MenuItem
                  key={x.value}
                  close={close}
                  onSelect={() => updateLayout(presetLayout(x.value, layout, window.innerHeight))}
                >
                  {x.label}
                </MenuItem>
              ))}
            </>
          )}
        </Menu>
        <Menu label="Phím tắt" trigger={<Keyboard size={16} aria-hidden="true" />} align="end" popClassName="keys-pop">
          <table className="keys">
            <tbody>
              {SHORTCUTS.map(([k, what]) => (
                <tr key={k}>
                  <td>
                    <span className="kbd">{k}</span>
                  </td>
                  <td>{what}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Menu>
        <Menu
          label="Xuất video: render MP4, tải về, lịch sử phiên bản"
          trigger={
            <>
              <Download size={15} aria-hidden="true" /> Xuất video
              {rendering > 0 && <span className="badge">đang render…</span>}
            </>
          }
          align="end"
          className="primary"
          popClassName="export-pop"
        >
          {state && (
            <RenderPanel
              projectId={projectId}
              version={state.version}
              canRender={placed.length > 0}
              jobs={renderJobs}
              onError={notify}
              onChanged={() => void loadJobs()}
              captions={timeline?.captions?.items?.length ?? 0}
              captionsMuted={!!timeline?.captions?.muted}
              run={run}
              onYouTube={setYtRender}
            />
          )}
          {state && (
            <VersionHistory
              projectId={projectId}
              headVersion={state.version}
              onRender={(version) =>
                void api
                  .POST("/api/projects/{project_id}/renders", {
                    params: { path: { project_id: projectId } },
                    body: { version },
                  })
                  .then(({ error }) => {
                    if (error) notify(errorMessage(error));
                    void loadJobs();
                  })
              }
            />
          )}
        </Menu>
        <button
          aria-pressed={chatOpen && layout.sideOpen}
          onClick={() => {
            const open = !(chatOpen && layout.sideOpen);
            setChatOpen(open);
            if (open && !layout.sideOpen) updateLayout({ sideOpen: true });
          }}
          title="Trợ lý: nhờ dựng video bằng lời (khung bên phải, thay chỗ khung thuộc tính)"
        >
          <Bot size={15} aria-hidden="true" /> Trợ lý
        </button>
        <IconButton
          icon={<PanelRight size={16} />}
          label={layout.sideOpen ? "Thu gọn khung thuộc tính" : "Mở khung thuộc tính"}
          active={layout.sideOpen}
          onClick={() => updateLayout({ sideOpen: !layout.sideOpen })}
        />
      </header>

      {layout.libOpen && (
        <Splitter
          orientation="vertical"
          area="s1"
          title="Kéo để đổi độ rộng thư viện · bấm đúp: mặc định"
          onStart={() => (dragBase.current = layout)}
          onDrag={(d) => updateLayout({ libW: dragBase.current.libW + d }, false)}
          onEnd={() => updateLayout({})}
          onReset={() => updateLayout({ libW: DEFAULT_LAYOUT.libW })}
        />
      )}
      {layout.sideOpen && (
        <Splitter
          orientation="vertical"
          area="s2"
          title="Kéo để đổi độ rộng khung bên phải · bấm đúp: mặc định"
          onStart={() => (dragBase.current = layout)}
          onDrag={(d) => updateLayout({ sideW: dragBase.current.sideW - d }, false)}
          onEnd={() => updateLayout({})}
          onReset={() => updateLayout({ sideW: DEFAULT_LAYOUT.sideW })}
        />
      )}
      <Splitter
        orientation="horizontal"
        area="s3"
        title="Kéo để đổi chiều cao timeline · bấm đúp: mặc định"
        onStart={() => (dragBase.current = layout)}
        onDrag={(d) => updateLayout({ tlH: dragBase.current.tlH - d }, false)}
        onEnd={() => updateLayout({})}
        onReset={() => updateLayout({ tlH: defaultTimelineHeight(window.innerHeight) })}
      />

      <nav className="rail" aria-label="Khung trái">
        {RAIL.map((r) => (
          <button
            key={r.tab}
            type="button"
            className="rail-btn"
            aria-label={r.label}
            title={r.label}
            aria-pressed={layout.libOpen && layout.leftTab === r.tab}
            onClick={() => updateLayout(railClick(layout, r.tab))}
          >
            {r.icon}
          </button>
        ))}
      </nav>

      <AssetPanel
        hidden={!layout.libOpen || layout.leftTab !== "library"}
        assets={assets}
        usedIds={usedAssetIds}
        ingestJobs={ingestJobs}
        analyzeJobs={analyzeJobs}
        onChanged={() => void loadAssets()}
        onAnalyze={(id) =>
          void api
            .POST("/api/assets/{asset_id}/analyze", { params: { path: { asset_id: id } } })
            .then(({ error }) => (error ? notify(errorMessage(error)) : void loadJobs()))
        }
        onUploaded={() => {
          void loadAssets();
          void loadJobs();
        }}
        onAppend={(id) => void run([{ op: "insert_clip", asset_id: id, volume_db: 0, frame_x: 0.5 }])}
        onInsertAtPlayhead={(id) =>
          void run([{ op: "insert_clip", asset_id: id, at_ms: Math.round(playhead), volume_db: 0, frame_x: 0.5 }])
        }
        onAddMusic={(id) => void addToTrack(id, "audio")}
        onAddBroll={(id) => void addToTrack(id, "cutaway")}
        onAddOverlay={(id) => void addToTrack(id, "overlay")}
        onError={notify}
      />

      <section className="preview" ref={stageRef}>
        <div
          className={`stage${previewDrop ? " drop-over" : ""}`}
          onClick={clearSelection}
          title="Space hoặc nút ▶ để phát/dừng"
          onDragOver={(e) => {
            if (!isAssetDrag([...e.dataTransfer.types])) return;
            e.preventDefault();
            e.dataTransfer.dropEffect = "copy";
            if (!previewDrop) setPreviewDrop(true);
          }}
          onDragLeave={(e) => {
            if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setPreviewDrop(false);
          }}
          onDrop={(e) => {
            if (!isAssetDrag([...e.dataTransfer.types])) return;
            e.preventDefault();
            setPreviewDrop(false);
            const id = e.dataTransfer.getData(ASSET_DRAG);
            const a = assetMap.get(id)?.ref;
            if (!a) return;
            const frame = e.currentTarget.querySelector(".preview-frame");
            const pt = frame ? framePoint(frame.getBoundingClientRect(), e.clientX, e.clientY) : { x: 0.5, y: 0.5 };
            // on the picture: an overlay where it was dropped; sound only: music at the playhead
            if (a.has_video) void addToTrack(id, "overlay", pt);
            else void addToTrack(id, "audio");
          }}
        >
          <PreviewFrame
            outputWidth={timeline?.output.width ?? 1920}
            outputHeight={timeline?.output.height ?? 1080}
            fit={outFit}
            videos={mainVideos}
            safeArea={safeArea}
          >
            <video ref={videoA} playsInline preload="auto" style={videoFit} />
            <video ref={videoB} playsInline preload="auto" style={videoFit} />
            {(() => {
              // E5c: dark corners of the clip under the playhead (the render uses FFmpeg vignette)
              const v = (clipAt(placed, playhead)?.clip as { effects?: { vignette?: number } | null } | undefined)
                ?.effects?.vignette;
              return v ? (
                <div className="fx-vignette" style={{ opacity: Math.min(1, v * 1.1) }} aria-hidden="true" />
              ) : null;
            })()}
            <video ref={videoBroll} className="broll" playsInline preload="auto" style={videoFit} />
            {/* eslint-disable-next-line @next/next/no-img-element -- a local proxy, not a page image */}
            <img ref={imgBroll} className="broll-img" alt="" style={videoFit} />
            {timeline && (
              <OverlayLayer
                tracks={tracks}
                playheadMs={playhead}
                playing={playing}
                startOf={startOf}
                isStill={(id) => Boolean(assetMap.get(id)?.ref?.still)}
                aspectOf={(id) => {
                  const r = assetMap.get(id)?.ref;
                  return r?.width && r?.height ? r.width / r.height : 16 / 9;
                }}
                srcFor={proxyUrl}
                outputAspect={timeline.output.width / timeline.output.height}
                selectedItemId={selectedItemId}
                onSelect={selectItem}
                onContext={(id, x, y) => openContext({ kind: "item", id }, x, y)}
                onTransform={(itemId, t) => void run([{ op: "set_item_transform", item_id: itemId, transform: t }])}
              />
            )}
            <TitleOverlay
              titles={placedTitles}
              playheadMs={playhead}
              selectedId={selectedTitleId}
              onSelect={(id) => {
                selectTitle(id);
              }}
              onContext={(id, x, y) => openContext({ kind: "title", id }, x, y)}
              run={run}
              warnings={layoutWarnings}
            />
            {timeline && (
              <CaptionOverlay
                text={timeline.captions?.muted ? null : (shownCaption?.caption.text ?? null)}
                style={timeline.captions?.style ?? {}}
                words={
                  shownCaption && timeline.captions?.style?.highlight
                    ? spokenWords(shownCaption.caption.text, shownCaption.caption.words, playhead - shownCaption.start)
                    : null
                }
                outputWidth={timeline.output.width}
                outputHeight={timeline.output.height}
              />
            )}
          </PreviewFrame>
        </div>
        <div className="transport">
          <button onClick={() => playerRef.current?.toggle()} disabled={!placed.length}>
            {playing ? "⏸" : "▶"}
          </button>
          <span className="mono">
            {formatMs(playhead)} / {formatMs(duration)}
          </span>
          {!placed.length && <span className="muted">Timeline trống — thêm video từ thư viện bên trái.</span>}
          <span style={{ flex: 1 }} />
          {(timeline?.output.height ?? 0) > (timeline?.output.width ?? 0) && (
            <IconButton
              icon={<Smartphone size={15} />}
              label={safeArea ? "Ẩn vùng YouTube Shorts che" : "Hiện vùng YouTube Shorts che (nút, tiêu đề)"}
              active={safeArea}
              onClick={toggleSafeArea}
            />
          )}
          <IconButton
            icon={fullscreen ? <Minimize size={15} /> : <Maximize size={15} />}
            label={fullscreen ? "Thoát toàn màn hình (Esc)" : "Xem toàn màn hình (Esc để thoát)"}
            active={fullscreen}
            onClick={() => toggleFullscreen(fullscreen ? null : stageRef.current)}
          />
        </div>
      </section>

      {layout.libOpen && layout.leftTab !== "library" && (
        <aside className="panel lib left-panel" aria-label={RAIL.find((r) => r.tab === layout.leftTab)?.label}>
          <h2 className="left-panel-title">{RAIL.find((r) => r.tab === layout.leftTab)?.label}</h2>
          {layout.leftTab === "transcript" && (
            <TranscriptPanel
              profileId={project?.profile_id}
              lines={transcriptLines}
              sources={transcriptSources}
              playheadMs={playhead}
              playing={playing}
              onSeek={seek}
              onTranscribe={transcribe}
              onError={notify}
              onShort={(a, b) => void createShort(a, b)}
              busy={busy}
              onCut={(startMs, endMs) =>
                run([{ op: "cut_range", start_ms: Math.round(startMs), end_ms: Math.round(endMs) }]).then((ok) => {
                  if (ok) seek(startMs);
                  return ok;
                })
              }
            />
          )}
          {layout.leftTab === "audio" && <AudioSearchPanel onFetched={() => void loadAssets()} onError={notify} />}
          {layout.leftTab === "effects" && (
            <EffectsPanel placed={placed} selected={selected ?? undefined} busy={busy} run={run} />
          )}
          {layout.leftTab === "titles" && (
            <TitlesPanel
              titles={placedTitles}
              playheadMs={playhead}
              busy={busy}
              selectedId={selectedTitleId}
              onSelect={selectTitle}
              onSeek={seek}
              run={run}
            />
          )}
          {layout.leftTab === "captions" && state && (
            <CaptionsPanel
              projectId={projectId}
              state={state}
              captions={placedCaptions}
              playheadMs={playhead}
              playing={playing}
              busy={busy}
              selectedId={selectedCaptionId}
              onSelect={selectCaption}
              onSeek={seek}
              run={run}
              onState={setState}
              onError={notify}
              narration={narration}
              narrating={!!narrateJob && (narrateJob.status === "queued" || narrateJob.status === "running")}
              onNarrate={
                tts?.installed
                  ? (ids) => void startNarrate({ voice_id: voiceId, caption_ids: ids, only_stale: false })
                  : undefined
              }
            />
          )}
        </aside>
      )}

      <div
        className="panel side"
        style={{ padding: 0, display: layout.sideOpen ? "flex" : "none", flexDirection: "column" }}
      >
        <div className="side-chat" style={{ display: chatOpen ? "flex" : "none" }}>
          <div className="side-chat-head">
            <strong>Trợ lý</strong>
            <span className="muted">· {project?.name ?? ""}</span>
            <span style={{ flex: 1 }} />
            <IconButton
              icon={<X size={14} />}
              label="Đóng trợ lý, về khung thuộc tính"
              onClick={() => setChatOpen(false)}
            />
          </div>
          {/* stays mounted while hidden, so an answer that is still coming is not cut off */}
          <AgentChat projectId={projectId} compact />
        </div>
        {timeline && !chatOpen && clipIds.length > 1 && (
          <MultiClipPanel
            clips={timeline.main.clips.filter((c) => clipIds.includes(c.id))}
            run={run}
            onDeselect={clearSelection}
          />
        )}
        {timeline && !chatOpen && clipIds.length < 2 && (
          <Inspector
            timeline={timeline}
            selection={selection}
            clipCount={placed.length}
            durationMs={duration}
            playheadMs={playhead}
            assets={assetMap}
            warnings={layoutWarnings}
            run={run}
            onDelete={deleteSelectionOrMark}
            onDeselect={clearSelection}
          />
        )}
      </div>

      {ctx && <ContextMenu x={ctx.x} y={ctx.y} items={ctx.items} onClose={closeCtx} />}

      <section className="timeline">
        <div className="tl-tools">
          <button
            onClick={split}
            disabled={busy || playhead <= 0 || playhead >= duration}
            title="Tách clip tại playhead (S)"
          >
            <Scissors size={14} aria-hidden="true" /> Tách
          </button>
          <button onClick={() => setMarkIn(playhead)} title="Đánh dấu điểm vào tại playhead (I)">
            Vào <span className="kbd">I</span>
          </button>
          <button onClick={() => setMarkOut(playhead)} title="Đánh dấu điểm ra tại playhead (O)">
            Ra <span className="kbd">O</span>
          </button>
          <button
            className="danger"
            onClick={() => void cutMarked()}
            disabled={busy || !hasMark}
            title="Cắt bỏ vùng đánh dấu vào–ra (X)"
          >
            Cắt vùng
            {hasMark && ` (${formatMs(Math.abs((markOut ?? 0) - (markIn ?? 0)))})`}
          </button>
          <button
            className="danger"
            onClick={deleteSelectionOrMark}
            disabled={busy || (!hasMark && !selectedId && !selectedItemId && !selectedCaptionId && !selectedTitleId)}
            title="Xoá thứ đang chọn (clip, b-roll, nhạc, lớp phủ, chữ, phụ đề) hoặc vùng đánh dấu — phím Delete"
          >
            <Trash size={14} aria-hidden="true" /> Xoá
          </button>
          <span className="tl-sep" aria-hidden="true" />
          <button
            onClick={() => hasMark && void createShort(Math.min(markIn!, markOut!), Math.max(markIn!, markOut!))}
            disabled={busy || !hasMark}
            title="Tạo project dọc 9:16 mới từ vùng đánh dấu (I/O); project này giữ nguyên"
          >
            <Smartphone size={14} aria-hidden="true" /> Tạo Short
          </button>
          <Menu
            label="Công cụ tự động (luôn xem trước rồi mới áp dụng)"
            trigger={
              <>
                <WandSparkles size={14} aria-hidden="true" /> Tự động
              </>
            }
            disabled={!placed.length}
          >
            {(close) => (
              <>
                <MenuItem close={close} onSelect={() => setSilenceOpen(true)}>
                  Tự cắt khoảng lặng…
                </MenuItem>
                <MenuItem close={close} onSelect={() => setFillerOpen(true)}>
                  Bỏ tiếng đệm (ừ, ờ…)…
                </MenuItem>
                <MenuItem close={close} onSelect={() => updateLayout({ leftTab: "captions", libOpen: true })}>
                  Tạo phụ đề từ lời thoại…
                </MenuItem>
                <MenuItem close={close} onSelect={() => setNarrateOpen(true)}>
                  Đọc phụ đề (giọng đọc)…
                </MenuItem>
              </>
            )}
          </Menu>
          <span style={{ flex: 1 }} />
          <span className="row muted">
            Zoom
            <IconButton
              icon={<Minus size={14} />}
              label="Thu nhỏ timeline (phím -)"
              onClick={() => zoomBy(1 / ZOOM_STEP)}
            />
            <input
              type="range"
              min={0}
              max={1000}
              value={Math.round(zoomToSlider(pxPerSec))}
              onChange={(e) => setPxPerSec(sliderToZoom(Number(e.target.value)))}
              aria-label="Zoom"
            />
            <IconButton
              icon={<Plus size={14} />}
              label="Phóng to timeline (phím =)"
              onClick={() => zoomBy(ZOOM_STEP)}
            />
            <button onClick={zoomToFit} disabled={!duration} title="Cả timeline vừa khung nhìn">
              Vừa khung
            </button>
          </span>
        </div>
        {silenceOpen && state && (
          <SilenceCutBar
            projectId={projectId}
            version={state.version}
            pending={pendingSpeech}
            onPreview={setPreviewCuts}
            onApplied={(st) => {
              setState(st);
              notify("Đã cắt khoảng lặng — Ctrl+Z để hoàn tác cả lượt.", "info");
            }}
            onError={notify}
            onClose={() => setSilenceOpen(false)}
          />
        )}
        {narrateOpen && state && (
          <NarrateBar
            projectId={projectId}
            tts={tts}
            voices={voices}
            voiceId={voiceId}
            onVoice={setVoiceId}
            onVoicesChanged={() => void loadVoices()}
            narration={narration}
            job={narrateJob}
            mark={hasMark ? { start: Math.min(markIn!, markOut!), end: Math.max(markIn!, markOut!) } : null}
            onStart={startNarrate}
            onError={notify}
            onClose={() => setNarrateOpen(false)}
            clips={timeline?.main.clips ?? []}
            run={run}
          />
        )}
        {fillerOpen && state && (
          <FillerCutBar
            projectId={projectId}
            version={state.version}
            onPreview={setPreviewCuts}
            onApplied={(st) => {
              setState(st);
              notify("Đã bỏ tiếng đệm — Ctrl+Z để hoàn tác cả lượt.", "info");
            }}
            onError={notify}
            onClose={() => setFillerOpen(false)}
          />
        )}
        <TimelineView
          placed={placed}
          orderLocked={orderLocked}
          onToggleOrderLock={toggleOrderLock}
          durationMs={duration}
          playheadMs={playhead}
          markIn={markIn}
          markOut={markOut}
          selectedId={selectedId}
          selectedIds={selectedClipSet}
          pxPerSec={pxPerSec}
          assets={assetMap}
          onSeek={seek}
          onSelect={selectClip}
          onMove={(clipId, toIndex) => void run([{ op: "move_clip", clip_id: clipId, to_index: toIndex }])}
          onTrim={(clipId, r) => void run([{ op: "trim_clip", clip_id: clipId, in_ms: r.in_ms, out_ms: r.out_ms }])}
          minClipMs={Math.ceil(frame)}
          analyses={analyses}
          previewCuts={previewCuts}
          tracks={tracks}
          selectedItemId={selectedItemId}
          onSelectItem={selectItem}
          startOf={startOf}
          onMoveItem={(itemId, atMs) => void run([{ op: "move_item", item_id: itemId, at_ms: atMs }])}
          captions={placedCaptions}
          captionsMuted={!!timeline?.captions?.muted}
          selectedCaptionId={selectedCaptionId}
          onSelectCaption={(id) => {
            selectCaption(id);
          }}
          onMoveCaption={(id, atMs) => void run([{ op: "move_caption", caption_id: id, at_ms: atMs }])}
          titles={placedTitles}
          selectedTitleId={selectedTitleId}
          onSelectTitle={(id) => {
            selectTitle(id);
          }}
          onMoveTitle={(id, atMs) => void run([{ op: "move_title", title_id: id, at_ms: atMs }])}
          run={run}
          onDropAsset={dropAsset}
          onContext={openContext}
          onTrimItem={(itemId, b, a) => {
            const trim: Operation = { op: "trim_item", item_id: itemId, in_ms: a.in_ms, out_ms: a.out_ms };
            const move: Operation = { op: "move_item", item_id: itemId, at_ms: a.start, track_id: null };
            if (a.start === b.start) void run([trim]);
            // growing to the left: move first (else the longer item may touch the next one); shrinking: trim first
            else void run(a.start < b.start ? [move, trim] : [trim, move]);
          }}
          onTrimSpan={(kind, id, b, a) => {
            const ops: Operation[] = [];
            if (kind === "caption") {
              if (a.duration !== b.duration)
                ops.push({ op: "set_caption", caption_id: id, duration_ms: a.duration, text: null });
            } else {
              if (a.start !== b.start) ops.push({ op: "move_title", title_id: id, at_ms: a.start });
              if (a.duration !== b.duration)
                ops.push({
                  op: "set_title",
                  title_id: id,
                  duration_ms: a.duration,
                  style_reset: false,
                  text: null,
                  subtitle: null,
                  template: null,
                });
            }
            if (ops.length) void run(ops);
          }}
        />
      </section>

      {ytRender && (
        <YouTubeUploadDialog
          projectId={projectId}
          renderJobId={ytRender}
          hasNarration={(timeline?.tracks ?? []).some((t) => t.name === "Lời đọc" && t.items.length > 0)}
          onClose={() => setYtRender(null)}
          onError={notify}
        />
      )}
      {toast && (
        <div
          className={`toast ${toast.kind === "info" ? "info" : ""}`}
          role="status"
          aria-live="polite"
          onClick={() => setToast(null)}
        >
          {toast.text}
          {toast.action && (
            <button
              className="toast-action"
              onClick={(e) => {
                e.stopPropagation();
                toast.action?.run();
                setToast(null);
              }}
            >
              {toast.action.label}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
