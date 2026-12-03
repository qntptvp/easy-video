"use client";

import {
  ArrowLeft,
  ArrowLeftRight,
  ArrowRight,
  ArrowUpDown,
  EighthNotes,
  Film,
  Image as ImageIcon,
  Maximize,
  PictureInPicture2,
  RotateCcw,
  Scissors,
  Bold,
  Captions as CaptionsIcon,
  Italic,
  Palette,
  Trash,
  Type,
  Video,
  X,
} from "lucide-react";
import { useEffect, useRef, type ReactNode } from "react";

import type { Asset, Operation, Schemas, Timeline } from "@/lib/api";
import { FIT_CHOICES, FPS_CHOICES, lengthWarning, platformOf, PLATFORMS, type Fit } from "@/lib/platforms";
import { formatMs, type ClipLike, type PlacedCaption, type PlacedClip } from "@/lib/timeline-math";
import { fullStyle, SWATCHES, TITLE_FONTS, type TitleStyleLike } from "@/lib/title-style";
import {
  ANIMATION_DEFAULT_MS,
  ITEM_ANIMATIONS,
  TEXT_ANIMATIONS,
  type Animation,
  type AnimationKind,
} from "@/lib/animations";
import {
  COLOR_PRESETS,
  colorPresetOf,
  NEUTRAL_COLOR,
  ZOOM_PRESETS,
  zoomPresetOf,
  type ClipEffects,
} from "@/lib/effects";
import {
  fittingDuration,
  maxTransitionMs,
  TRANSITION_MIN_MS,
  TRANSITIONS,
  type TransitionKind,
} from "@/lib/transitions";

import ColorField from "@/components/ui/ColorField";
import Field from "@/components/ui/Field";
import VolumeField from "@/components/ui/VolumeField";
import IconButton from "@/components/ui/IconButton";
import Section from "@/components/ui/Section";
import TextField from "@/components/ui/TextField";

import { TEMPLATE_POS, TEMPLATE_SIZE, TEMPLATES, type PlacedTitle } from "./TitlesPanel";

type Track = Schemas["Track"];
type Clip = Schemas["Clip"];
type Item = Schemas["TrackItem"];
type Transform = NonNullable<Item["transform"]>;

/** The one selected thing in the editor (see the editor-ui skill: one selection at a time). */
export type Selection =
  | { kind: "clip"; placed: PlacedClip }
  | { kind: "item"; track: Track; item: Item; start: number }
  | { kind: "caption"; placed: PlacedCaption<Schemas["Caption"]> }
  | { kind: "title"; placed: PlacedTitle }
  | null;

type Run = (ops: Operation[]) => Promise<boolean>;

type Props = {
  timeline: Timeline;
  selection: Selection;
  clipCount: number;
  durationMs: number;
  playheadMs: number;
  assets: Map<string, Asset>;
  /** element id → layout problem (a text crossing the frame edge) */
  warnings?: Map<string, string>;
  run: Run;
  onDelete: () => void;
  onDeselect: () => void;
};

export const OVERLAY_DEFAULT: Transform = {
  x: 0.82,
  y: 0.2,
  scale: 0.28,
  opacity: 1,
  rotation: 0,
  flip_h: false,
  flip_v: false,
};

const sec = (ms: number) => Math.round(ms) / 1000;
const ms = (s: number) => Math.round(s * 1000);
const pct = (f: number) => Math.round(f * 1000) / 10;

/** Properties of the selected thing; nothing selected = the output settings. */
export default function Inspector(p: Props) {
  const s = p.selection;
  const ref = useRef<HTMLElement>(null);
  const key = selectionKey(s);
  // a new selection starts at the top of the (scrolling) right column, header in view
  useEffect(() => {
    const col = ref.current?.parentElement;
    if (col) col.scrollTop = 0;
  }, [key]);
  return (
    <aside ref={ref} className="panel side inspector">
      {!s && <OutputProps {...p} />}
      {s?.kind === "clip" && <ClipProps {...p} pc={s.placed} />}
      {s?.kind === "item" && <ItemProps {...p} track={s.track} item={s.item} start={s.start} />}
      {s?.kind === "caption" && <CaptionProps {...p} pc={s.placed} />}
      {s?.kind === "title" && <TitleProps {...p} pt={s.placed} />}
    </aside>
  );
}

function selectionKey(s: Selection): string {
  if (!s) return "";
  if (s.kind === "clip") return s.placed.clip.id;
  if (s.kind === "item") return s.item.id;
  if (s.kind === "caption") return s.placed.caption.id;
  return s.placed.title.id;
}

/** Kind colour, icon, name; delete and deselect. Same for every kind. */
function Header({
  kind,
  icon,
  label,
  name,
  onDelete,
  onDeselect,
}: {
  kind: string;
  icon: ReactNode;
  label: string;
  name?: string;
  onDelete: () => void;
  onDeselect: () => void;
}) {
  return (
    <div className={`insp-head kind-${kind}`}>
      <span className="insp-icon" aria-hidden="true">
        {icon}
      </span>
      <div className="insp-title">
        <strong>{label}</strong>
        {name && (
          <span className="muted insp-name" title={name}>
            {name}
          </span>
        )}
      </div>
      <IconButton icon={<Trash size={15} />} label={`Xoá ${label.toLowerCase()} (Delete)`} danger onClick={onDelete} />
      <IconButton icon={<X size={15} />} label="Bỏ chọn (Esc)" onClick={onDeselect} />
    </div>
  );
}

function Readout({ children }: { children: ReactNode }) {
  return <div className="muted insp-readout">{children}</div>;
}

// ---------------------------------------------------------------- main-track clip

function ClipProps({
  pc,
  assets,
  run,
  playheadMs,
  clipCount,
  timeline,
  onDelete,
  onDeselect,
}: Props & { pc: PlacedClip }) {
  const c = pc.clip;
  const asset = assets.get(c.asset_id);
  const srcLen = asset?.ref?.duration_ms ?? c.out_ms;
  const inside = playheadMs > pc.start && playheadMs < pc.end;
  const srcAt = c.in_ms + (playheadMs - pc.start);
  const fit = (timeline.output.fit ?? "contain") as Fit;
  return (
    <>
      <Header
        kind="main"
        icon={<Video size={16} />}
        label={`Clip ${pc.index + 1}`}
        name={asset?.original_name}
        onDelete={onDelete}
        onDeselect={onDeselect}
      />
      <Section title="Thời gian">
        <Readout>
          Trên timeline {formatMs(pc.start)} → {formatMs(pc.end)}
        </Readout>
        <div className="insp-grid">
          <Field
            label="Vào"
            unit="s"
            value={sec(c.in_ms)}
            min={0}
            max={sec(c.out_ms) - 0.001}
            step={0.1}
            decimals={3}
            hint="Điểm bắt đầu trong file gốc"
            onCommit={(v) => void run([{ op: "trim_clip", clip_id: c.id, in_ms: ms(v) }])}
          />
          <Field
            label="Ra"
            unit="s"
            value={sec(c.out_ms)}
            min={sec(c.in_ms) + 0.001}
            max={sec(srcLen)}
            step={0.1}
            decimals={3}
            hint="Điểm kết thúc trong file gốc"
            onCommit={(v) => void run([{ op: "trim_clip", clip_id: c.id, out_ms: ms(v) }])}
          />
        </div>
        <div className="insp-actions">
          <button
            disabled={!inside}
            title="Bỏ phần đầu clip, tới playhead"
            onClick={() => void run([{ op: "trim_clip", clip_id: c.id, in_ms: Math.round(srcAt) }])}
          >
            <Scissors size={14} aria-hidden="true" /> Cắt đầu tới playhead
          </button>
          <button
            disabled={!inside}
            title="Bỏ phần cuối clip, từ playhead"
            onClick={() => void run([{ op: "trim_clip", clip_id: c.id, out_ms: Math.round(srcAt) }])}
          >
            <Scissors size={14} aria-hidden="true" /> Cắt đuôi từ playhead
          </button>
        </div>
        <div className="insp-actions">
          <span className="field-label">Thứ tự</span>
          <IconButton
            icon={<ArrowLeft size={15} />}
            label="Lên trước một clip"
            disabled={pc.index === 0}
            onClick={() => void run([{ op: "move_clip", clip_id: c.id, to_index: pc.index - 1 }])}
          />
          <IconButton
            icon={<ArrowRight size={15} />}
            label="Ra sau một clip"
            disabled={pc.index >= clipCount - 1}
            onClick={() => void run([{ op: "move_clip", clip_id: c.id, to_index: pc.index + 1 }])}
          />
        </div>
      </Section>
      <EffectsSection clip={c} run={run} />
      {pc.index > 0 && <TransitionSection clip={c} prev={timeline.main.clips[pc.index - 1]} run={run} />}
      <Section title="Âm thanh">
        <VolumeField
          label="Âm lượng"
          value={c.volume_db ?? 0}
          onCommit={(v) => void run([{ op: "set_clip_volume", clip_id: c.id, volume_db: v }])}
        />
      </Section>
      {fit === "cover" && (
        <Section title="Khung">
          <Field
            label="Vị trí khung"
            unit="%"
            value={pct(c.frame_x ?? 0.5)}
            min={0}
            max={100}
            step={1}
            decimals={1}
            hint="Khung đầu ra hẹp hơn hình: 0 = giữ phần bên trái, 50 = giữa, 100 = bên phải"
            onCommit={(v) => void run([{ op: "set_clip_frame", clip_id: c.id, frame_x: v / 100 }])}
          />
        </Section>
      )}
    </>
  );
}

/** v7 (E5c): colour, blur, vignette, slow zoom of a main clip. Every change is one undoable
 * edit (set_clip_effects); a preset only fills in the values. */
function EffectsSection({ clip, run }: { clip: ClipLike; run: Run }) {
  const fx = ((clip as { effects?: ClipEffects | null }).effects ?? {}) as ClipEffects;
  const color = { ...NEUTRAL_COLOR, ...(fx.color ?? {}) };
  const set = (patch: Partial<ClipEffects>) =>
    void run([{ op: "set_clip_effects", clip_id: clip.id, effects: { ...fx, ...patch } }]);
  const setColor = (patch: Partial<typeof color>) => set({ color: { ...color, ...patch } });
  const preset = colorPresetOf(fx);
  const zoom = zoomPresetOf(fx);
  return (
    <Section title="Màu & hiệu ứng">
      <label className="field">
        <span className="field-label">Bộ lọc</span>
        <select
          value={preset ?? ""}
          onChange={(e) => {
            const p = COLOR_PRESETS.find((x) => x.key === e.target.value);
            set(p ? { color: p.color, vignette: p.vignette ?? fx.vignette ?? 0 } : { color: null });
          }}
        >
          <option value="">Không</option>
          {COLOR_PRESETS.map((x) => (
            <option key={x.key} value={x.key}>
              {x.label}
            </option>
          ))}
          {preset === "custom" && <option value="custom">Tuỳ chỉnh</option>}
        </select>
      </label>
      <div className="insp-grid">
        <Field
          label="Độ sáng"
          unit="%"
          value={Math.round(color.brightness * 100)}
          min={-50}
          max={50}
          step={1}
          decimals={0}
          hint="0 = như gốc"
          onCommit={(v) => setColor({ brightness: v / 100 })}
        />
        <Field
          label="Tương phản"
          unit="%"
          value={Math.round(color.contrast * 100)}
          min={50}
          max={200}
          step={1}
          decimals={0}
          hint="100 = như gốc"
          onCommit={(v) => setColor({ contrast: v / 100 })}
        />
        <Field
          label="Bão hoà"
          unit="%"
          value={Math.round(color.saturation * 100)}
          min={0}
          max={300}
          step={1}
          decimals={0}
          hint="0 = đen trắng, 100 = như gốc"
          onCommit={(v) => setColor({ saturation: v / 100 })}
        />
        <Field
          label="Độ ấm"
          unit=""
          value={Math.round(color.warmth * 100)}
          min={-100}
          max={100}
          step={1}
          decimals={0}
          hint="âm = lạnh (xanh), dương = ấm (cam), 0 = như gốc"
          onCommit={(v) => setColor({ warmth: v / 100 })}
        />
        <Field
          label="Làm mờ"
          unit="%"
          value={Math.round((fx.blur ?? 0) * 100)}
          min={0}
          max={100}
          step={1}
          decimals={0}
          hint="0 = không mờ"
          onCommit={(v) => set({ blur: v / 100 })}
        />
        <Field
          label="Viền tối"
          unit="%"
          value={Math.round((fx.vignette ?? 0) * 100)}
          min={0}
          max={100}
          step={1}
          decimals={0}
          hint="Tối dần ở các góc hình"
          onCommit={(v) => set({ vignette: v / 100 })}
        />
      </div>
      <label className="field">
        <span className="field-label">Zoom chậm</span>
        <select
          value={zoom ?? ""}
          onChange={(e) => set({ zoom: ZOOM_PRESETS.find((x) => x.key === e.target.value)?.zoom ?? null })}
          title="Phóng hoặc lia chậm từ khung đầu tới khung cuối của clip (hợp với cảnh đứng yên, ảnh món ăn)"
        >
          <option value="">Không</option>
          {ZOOM_PRESETS.map((x) => (
            <option key={x.key} value={x.key}>
              {x.label}
            </option>
          ))}
          {zoom === "custom" && <option value="custom">Tuỳ chỉnh</option>}
        </select>
      </label>
      <div className="insp-actions">
        <button
          disabled={!(clip as { effects?: unknown }).effects}
          onClick={() => void run([{ op: "set_clip_effects", clip_id: clip.id, effects: null }])}
        >
          Đặt lại màu & hiệu ứng
        </button>
      </div>
    </Section>
  );
}

/** v7 (E5d): how a text or a picture comes in and goes out (one set_animation edit). */
function AnimationSection({
  target,
  el,
  kinds,
  run,
}: {
  target: string;
  el: { animation_in?: Animation | null; animation_out?: Animation | null };
  kinds: readonly { kind: AnimationKind; label: string }[];
  run: Run;
}) {
  const cur = { animation_in: el.animation_in ?? null, animation_out: el.animation_out ?? null };
  const set = (patch: Partial<typeof cur>) => void run([{ op: "set_animation", target_id: target, ...cur, ...patch }]);
  const pick = (which: "animation_in" | "animation_out", label: string) => (
    <label className="field">
      <span className="field-label">{label}</span>
      <select
        value={cur[which]?.kind ?? ""}
        onChange={(e) =>
          set({
            [which]: e.target.value
              ? { kind: e.target.value as AnimationKind, duration_ms: cur[which]?.duration_ms ?? ANIMATION_DEFAULT_MS }
              : null,
          })
        }
      >
        <option value="">Không</option>
        {kinds.map((k) => (
          <option key={k.kind} value={k.kind}>
            {k.label}
          </option>
        ))}
      </select>
    </label>
  );
  return (
    <Section title="Hoạt ảnh">
      {pick("animation_in", "Vào")}
      {cur.animation_in && (
        <Field
          label="Thời lượng vào"
          unit="s"
          value={sec(cur.animation_in.duration_ms)}
          min={0.1}
          max={3}
          step={0.1}
          decimals={2}
          hint="Dài hơn nửa thời gian hiện thì được rút ngắn khi render"
          onCommit={(v) => set({ animation_in: { ...cur.animation_in!, duration_ms: ms(v) } })}
        />
      )}
      {pick("animation_out", "Ra")}
      {cur.animation_out && (
        <Field
          label="Thời lượng ra"
          unit="s"
          value={sec(cur.animation_out.duration_ms)}
          min={0.1}
          max={3}
          step={0.1}
          decimals={2}
          hint="Chạy ngược chuyển động vào: trượt về chỗ cũ, mờ đi"
          onCommit={(v) => set({ animation_out: { ...cur.animation_out!, duration_ms: ms(v) } })}
        />
      )}
    </Section>
  );
}

/** v7: how this clip comes in over the end of the one before (A1). */
function TransitionSection({ clip, prev, run }: { clip: ClipLike; prev: Clip; run: Run }) {
  const t = clip.transition_in ?? null;
  const cap = maxTransitionMs(prev, clip);
  const fits = fittingDuration(prev, clip);
  return (
    <Section title="Chuyển cảnh vào">
      <label className="field">
        <span className="field-label">Kiểu</span>
        <select
          value={t?.kind ?? ""}
          disabled={!t && fits === null}
          title={fits === null ? "Hai clip quá ngắn để chuyển cảnh" : "Chuyển từ clip trước sang clip này"}
          onChange={(e) => {
            const kind = (e.target.value || null) as TransitionKind | null;
            void run([
              {
                op: "set_transition",
                clip_id: clip.id,
                kind,
                duration_ms: t?.duration_ms ?? fits ?? TRANSITION_MIN_MS,
              },
            ]);
          }}
        >
          <option value="">Cắt thẳng (không có)</option>
          {TRANSITIONS.map((x) => (
            <option key={x.kind} value={x.kind} title={x.hint}>
              {x.label}
            </option>
          ))}
        </select>
      </label>
      {t && (
        <Field
          label="Thời lượng"
          unit="s"
          value={sec(t.duration_ms)}
          min={sec(TRANSITION_MIN_MS)}
          max={sec(cap)}
          step={0.1}
          decimals={2}
          hint={`Hai clip chồng lên nhau trong lúc chuyển: video ngắn đi đúng bằng thời lượng này (tối đa ${sec(cap)} s, nửa clip ngắn hơn)`}
          onCommit={(v) =>
            void run([{ op: "set_transition", clip_id: clip.id, kind: t.kind as TransitionKind, duration_ms: ms(v) }])
          }
        />
      )}
    </Section>
  );
}

// ---------------------------------------------------------------- b-roll / overlay / music item

function ItemProps({
  track,
  item,
  start,
  assets,
  run,
  onDelete,
  onDeselect,
}: Props & { track: Track; item: Item; start: number }) {
  const asset = assets.get(item.asset_id);
  const still = !!asset?.ref?.still;
  const video = track.kind === "video";
  const t = item.transform;
  const kind = !video ? "music" : t ? "overlay" : "broll";
  const label = !video ? "Âm thanh" : t ? "Lớp phủ" : "Cảnh chèn";
  const icon = !video ? <EighthNotes size={16} /> : still ? <ImageIcon size={16} /> : <Film size={16} />;
  const len = item.out_ms - item.in_ms;
  const setT = (patch: Partial<Transform>) =>
    void run([{ op: "set_item_transform", item_id: item.id, transform: { ...(t ?? OVERLAY_DEFAULT), ...patch } }]);

  return (
    <>
      <Header
        kind={kind}
        icon={icon}
        label={label}
        name={asset?.original_name}
        onDelete={onDelete}
        onDeselect={onDeselect}
      />
      <Section title="Thời gian">
        <div className="insp-grid">
          <Field
            label="Bắt đầu"
            unit="s"
            value={sec(start)}
            min={0}
            step={0.1}
            decimals={3}
            onCommit={(v) => void run([{ op: "move_item", item_id: item.id, at_ms: ms(v) }])}
          />
          <Field
            label="Độ dài"
            unit="s"
            value={sec(len)}
            min={0.04}
            max={still ? undefined : sec((asset?.ref?.duration_ms ?? item.out_ms) - item.in_ms)}
            step={0.1}
            decimals={3}
            onCommit={(v) => void run([{ op: "trim_item", item_id: item.id, out_ms: item.in_ms + ms(v) }])}
          />
        </div>
        <Readout>
          {still ? "Ảnh tĩnh" : `Nguồn ${formatMs(item.in_ms)} → ${formatMs(item.out_ms)}`} ·{" "}
          {item.anchor ? "gắn vào clip, đi theo khi cắt" : "vị trí cố định"}
        </Readout>
      </Section>
      {video && (
        <Section title="Hình">
          <div className="segmented" role="group" aria-label="Cách hiện">
            <button
              aria-pressed={!t}
              onClick={() => t && void run([{ op: "set_item_transform", item_id: item.id, transform: null }])}
            >
              <Maximize size={14} aria-hidden="true" /> Toàn khung
            </button>
            <button aria-pressed={!!t} onClick={() => !t && setT({})}>
              <PictureInPicture2 size={14} aria-hidden="true" /> Lớp phủ
            </button>
          </div>
          {t && (
            <>
              <div className="insp-grid">
                <Field
                  label="X"
                  unit="%"
                  value={pct(t.x)}
                  min={-50}
                  max={150}
                  decimals={1}
                  hint="Tâm, tính từ mép trái khung"
                  onCommit={(v) => setT({ x: v / 100 })}
                />
                <Field
                  label="Y"
                  unit="%"
                  value={pct(t.y)}
                  min={-50}
                  max={150}
                  decimals={1}
                  hint="Tâm, tính từ mép trên khung"
                  onCommit={(v) => setT({ y: v / 100 })}
                />
                <Field
                  label="Cỡ"
                  unit="%"
                  value={pct(t.scale)}
                  min={2}
                  max={300}
                  decimals={1}
                  hint="Chiều rộng so với khung"
                  onCommit={(v) => setT({ scale: v / 100 })}
                />
                <Field
                  label="Góc"
                  unit="°"
                  value={t.rotation ?? 0}
                  min={-180}
                  max={180}
                  decimals={1}
                  hint="Theo chiều kim đồng hồ"
                  onCommit={(v) => setT({ rotation: v })}
                />
                <Field
                  label="Độ đậm"
                  unit="%"
                  value={Math.round((t.opacity ?? 1) * 100)}
                  min={5}
                  max={100}
                  decimals={0}
                  onCommit={(v) => setT({ opacity: v / 100 })}
                />
              </div>
              <div className="insp-actions">
                <IconButton
                  icon={<ArrowLeftRight size={15} />}
                  label="Lật ngang"
                  active={!!t.flip_h}
                  onClick={() => setT({ flip_h: !t.flip_h })}
                />
                <IconButton
                  icon={<ArrowUpDown size={15} />}
                  label="Lật dọc"
                  active={!!t.flip_v}
                  onClick={() => setT({ flip_v: !t.flip_v })}
                />
                <IconButton
                  icon={<RotateCcw size={15} />}
                  label="Bỏ xoay, lật và độ mờ"
                  onClick={() => setT({ rotation: 0, flip_h: false, flip_v: false, opacity: 1 })}
                />
              </div>
            </>
          )}
        </Section>
      )}
      {video && <AnimationSection target={item.id} el={item} kinds={ITEM_ANIMATIONS} run={run} />}
      {!still && (
        <Section title="Âm thanh">
          <VolumeField
            label="Âm lượng"
            value={item.volume_db ?? 0}
            onCommit={(v) => void run([{ op: "set_item_audio", item_id: item.id, volume_db: v }])}
          />
          <div className="insp-grid">
            <Field
              label="Fade vào"
              unit="s"
              value={sec(item.fade_in_ms ?? 0)}
              min={0}
              step={0.1}
              decimals={2}
              onCommit={(v) => void run([{ op: "set_item_audio", item_id: item.id, fade_in_ms: ms(v) }])}
            />
            <Field
              label="Fade ra"
              unit="s"
              value={sec(item.fade_out_ms ?? 0)}
              min={0}
              step={0.1}
              decimals={2}
              onCommit={(v) => void run([{ op: "set_item_audio", item_id: item.id, fade_out_ms: ms(v) }])}
            />
          </div>
          {video && track.muted && <Readout>Track này đang tắt tiếng (nút loa ở đầu làn).</Readout>}
        </Section>
      )}
    </>
  );
}

// ---------------------------------------------------------------- caption

function CaptionProps({
  pc,
  run,
  playheadMs,
  onDelete,
  onDeselect,
}: Props & { pc: PlacedCaption<Schemas["Caption"]> }) {
  const c = pc.caption;
  const inside = playheadMs > pc.start && playheadMs < pc.start + c.duration_ms;
  return (
    <>
      <Header
        kind="caption"
        icon={<CaptionsIcon size={16} />}
        label="Câu phụ đề"
        onDelete={onDelete}
        onDeselect={onDeselect}
      />
      <Section title="Nội dung">
        <TextField
          label="Chữ"
          value={c.text}
          multiline
          maxLength={200}
          onCommit={(text) => void run([{ op: "set_caption", caption_id: c.id, text }])}
        />
        <Readout>Kiểu chữ áp dụng cho mọi câu: chỉnh ở tab Phụ đề.</Readout>
      </Section>
      <Section title="Thời gian">
        <div className="insp-grid">
          <Field
            label="Bắt đầu"
            unit="s"
            value={sec(pc.start)}
            min={0}
            step={0.1}
            decimals={3}
            onCommit={(v) => void run([{ op: "move_caption", caption_id: c.id, at_ms: ms(v) }])}
          />
          <Field
            label="Độ dài"
            unit="s"
            value={sec(c.duration_ms)}
            min={0.1}
            max={60}
            step={0.1}
            decimals={3}
            onCommit={(v) => void run([{ op: "set_caption", caption_id: c.id, duration_ms: ms(v) }])}
          />
        </div>
        <div className="insp-actions">
          <button
            disabled={!inside}
            title="Chia câu làm hai tại playhead"
            onClick={() => void run([{ op: "split_caption", caption_id: c.id, at_ms: Math.round(playheadMs) }])}
          >
            <Scissors size={14} aria-hidden="true" /> Tách tại playhead
          </button>
          <button onClick={() => void run([{ op: "merge_captions", caption_id: c.id }])}>Gộp với câu sau</button>
        </div>
      </Section>
    </>
  );
}

// ---------------------------------------------------------------- text element

function TitleProps({ pt, run, warnings, onDelete, onDeselect }: Props & { pt: PlacedTitle }) {
  const t = pt.title;
  const [dx, dy] = TEMPLATE_POS[t.template];
  const x = t.x ?? dx;
  const y = t.y ?? dy;
  const set = (patch: Omit<Extract<Operation, { op: "set_title" }>, "op" | "title_id" | "style_reset">) =>
    void run([{ op: "set_title", title_id: t.id, style_reset: false, ...patch } as Operation]);
  return (
    <>
      <Header kind="text" icon={<Type size={16} />} label="Chữ" onDelete={onDelete} onDeselect={onDeselect} />
      <Section title="Nội dung">
        <label className="insp-row">
          <span className="field-label">Bố cục</span>
          <select
            value={t.template}
            onChange={(e) => set({ template: e.target.value as typeof t.template })}
            title={TEMPLATES.find((x) => x.id === t.template)?.hint}
          >
            {TEMPLATES.map((x) => (
              <option key={x.id} value={x.id}>
                {x.label}
              </option>
            ))}
          </select>
        </label>
        <TextField label="Chữ" value={t.text} multiline maxLength={200} onCommit={(text) => set({ text })} />
        {t.template === "lower_third" && (
          <TextField
            label="Dòng mô tả"
            value={t.subtitle ?? ""}
            maxLength={200}
            allowEmpty
            onCommit={(subtitle) => set({ subtitle })}
          />
        )}
      </Section>
      <Section title="Thời gian">
        <div className="insp-grid">
          <Field
            label="Bắt đầu"
            unit="s"
            value={sec(pt.start)}
            min={0}
            step={0.1}
            decimals={3}
            onCommit={(v) => void run([{ op: "move_title", title_id: t.id, at_ms: ms(v) }])}
          />
          <Field
            label="Độ dài"
            unit="s"
            value={sec(t.duration_ms)}
            min={0.1}
            max={600}
            step={0.1}
            decimals={3}
            onCommit={(v) => set({ duration_ms: ms(v) })}
          />
        </div>
      </Section>
      <AnimationSection target={t.id} el={t} kinds={TEXT_ANIMATIONS} run={run} />
      <Section title="Hình">
        <div className="insp-grid">
          <Field
            label="X"
            unit="%"
            value={pct(x)}
            min={-50}
            max={150}
            decimals={1}
            hint="Tâm, tính từ mép trái khung"
            onCommit={(v) => set({ x: v / 100, y })}
          />
          <Field
            label="Y"
            unit="%"
            value={pct(y)}
            min={-50}
            max={150}
            decimals={1}
            hint="Tâm, tính từ mép trên khung"
            onCommit={(v) => set({ x, y: v / 100 })}
          />
          <Field
            label="Cỡ chữ"
            unit="px"
            value={t.size ?? TEMPLATE_SIZE[t.template]}
            min={8}
            max={600}
            decimals={0}
            hint="Tính theo khung cao 1080"
            onCommit={(v) => set({ size: v })}
          />
          <Field
            label="Chiều rộng"
            unit="%"
            value={pct(t.width ?? 1)}
            min={5}
            max={100}
            decimals={1}
            hint="Khung chữ, tính theo chiều ngang khung hình; chữ tự xuống dòng trong khung. Kéo hai cạnh bên trên khung hình cũng được."
            onCommit={(v) => set({ x, y, width: v / 100 })}
          />
          <Field
            label="Góc"
            unit="°"
            value={t.rotation ?? 0}
            min={-180}
            max={180}
            decimals={1}
            onCommit={(v) => set({ rotation: v })}
          />
          <Field
            label="Độ đậm"
            unit="%"
            value={Math.round((t.opacity ?? 1) * 100)}
            min={5}
            max={100}
            decimals={0}
            onCommit={(v) => set({ opacity: v / 100 })}
          />
        </div>
        {t.x == null && <Readout>Đang ở chỗ mặc định của mẫu. Kéo trên khung hình để đặt chỗ khác.</Readout>}
        {t.width == null && (
          <Readout>Chưa có chiều rộng: chữ chỉ xuống dòng ở mép khung hình. Đặt chiều rộng để chữ nằm gọn.</Readout>
        )}
        {warnings?.get(t.id) && (
          <div className="insp-warn" role="status">
            {warnings.get(t.id)}
          </div>
        )}
      </Section>
      <StyleSection pt={pt} run={run} />
    </>
  );
}

/** The look of the template, as a TitleStyle (start point when "own look" is switched on). */
function templateLook(template: string): TitleStyleLike {
  return template === "title"
    ? { outline: 4, box: false }
    : { outline: 0, box: true, box_color: "#000000", box_opacity: 0.7, box_padding: template === "label" ? 10 : 14 };
}

/** Font, colours, outline, shadow, background box, fade (schema v5 TitleStyle). */
function StyleSection({ pt, run }: { pt: PlacedTitle; run: Run }) {
  const t = pt.title;
  const own = (t as { style?: TitleStyleLike | null }).style ?? null;
  const st = fullStyle(own);
  const set = (patch: TitleStyleLike) =>
    void run([{ op: "set_title", title_id: t.id, style: { ...st, ...patch } } as unknown as Operation]);
  if (!own) {
    return (
      <Section title="Kiểu chữ">
        <Readout>Đang dùng kiểu có sẵn của bố cục này.</Readout>
        <div className="insp-actions">
          <button
            onClick={() =>
              void run([
                {
                  op: "set_title",
                  title_id: t.id,
                  style: fullStyle(templateLook(t.template)),
                } as unknown as Operation,
              ])
            }
          >
            <Palette size={14} aria-hidden="true" /> Tự chỉnh màu, nền, phông
          </button>
        </div>
      </Section>
    );
  }
  return (
    <Section
      title="Kiểu chữ"
      actions={
        <button
          className="link-btn"
          title="Bỏ kiểu riêng, về kiểu có sẵn của bố cục"
          onClick={() => void run([{ op: "set_title", title_id: t.id, style_reset: true } as unknown as Operation])}
        >
          Về mặc định
        </button>
      }
    >
      <div className="insp-row">
        <span className="field-label">Phông</span>
        <select value={st.font} onChange={(e) => set({ font: e.target.value })} aria-label="Phông chữ">
          {TITLE_FONTS.map((f) => (
            <option key={f} value={f} style={{ fontFamily: f }}>
              {f}
            </option>
          ))}
        </select>
        <IconButton
          icon={<Bold size={15} />}
          label="Chữ đậm"
          active={st.bold}
          onClick={() => set({ bold: !st.bold })}
        />
        <IconButton
          icon={<Italic size={15} />}
          label="Chữ nghiêng"
          active={st.italic}
          onClick={() => set({ italic: !st.italic })}
        />
      </div>
      <ColorField label="Màu chữ" value={st.color} swatches={SWATCHES} onCommit={(color) => set({ color })} />

      <div className="insp-sub">Viền</div>
      <div className="insp-grid">
        <Field
          label="Dày"
          unit="px"
          value={st.outline}
          min={0}
          max={20}
          step={0.5}
          decimals={1}
          onCommit={(v) => set({ outline: v })}
        />
      </div>
      {st.outline > 0 && (
        <ColorField
          label="Màu viền"
          value={st.outline_color}
          swatches={SWATCHES}
          onCommit={(c) => set({ outline_color: c })}
        />
      )}

      <div className="insp-sub">Bóng đổ</div>
      <div className="insp-grid">
        <Field
          label="Lệch"
          unit="px"
          value={st.shadow}
          min={0}
          max={20}
          step={0.5}
          decimals={1}
          onCommit={(v) => set({ shadow: v })}
        />
      </div>
      {st.shadow > 0 && (
        <ColorField
          label="Màu bóng"
          value={st.shadow_color}
          swatches={SWATCHES}
          onCommit={(c) => set({ shadow_color: c })}
        />
      )}

      <label className="insp-row insp-sub">
        <input type="checkbox" checked={st.box} onChange={(e) => set({ box: e.target.checked })} />
        Nền chữ
      </label>
      {st.box && (
        <>
          <ColorField
            label="Màu nền"
            value={st.box_color}
            swatches={SWATCHES}
            onCommit={(c) => set({ box_color: c })}
          />
          <div className="insp-grid">
            <Field
              label="Độ đậm"
              unit="%"
              value={Math.round(st.box_opacity * 100)}
              min={0}
              max={100}
              decimals={0}
              onCommit={(v) => set({ box_opacity: v / 100 })}
            />
            <Field
              label="Đệm"
              unit="px"
              value={st.box_padding}
              min={0}
              max={60}
              decimals={0}
              hint="Khoảng cách từ chữ tới mép nền (khung cao 1080)"
              onCommit={(v) => set({ box_padding: v })}
            />
          </div>
        </>
      )}

      <div className="insp-grid">
        <Field
          label="Hiện dần"
          unit="ms"
          value={st.fade_ms}
          min={0}
          max={1000}
          step={50}
          decimals={0}
          hint="Hiện dần lúc vào và tắt dần lúc ra; 0 = hiện ngay"
          onCommit={(v) => set({ fade_ms: v })}
        />
      </div>
    </Section>
  );
}

// ---------------------------------------------------------------- nothing selected: output

function OutputProps({ timeline, durationMs, run }: Props) {
  const out = timeline.output;
  const fit = (out.fit ?? "contain") as Fit;
  const platform = platformOf(out);
  const fpsIndex = FPS_CHOICES.findIndex((f) => f.fps.num === out.fps.num && f.fps.den === out.fps.den);
  const warning = lengthWarning(platform, durationMs);
  return (
    <>
      <div className="insp-head">
        <div className="insp-title">
          <strong>Đầu ra</strong>
          <span className="muted insp-name">
            {out.width}×{out.height}
          </span>
        </div>
      </div>
      <p className="muted insp-hint">Chọn một thứ trên timeline hoặc trên khung hình để chỉnh thuộc tính của nó.</p>
      <Section title="Khung hình">
        <label className="insp-row">
          <span className="field-label">Nền tảng</span>
          <select
            value={platform?.id ?? ""}
            onChange={(e) => {
              const pl = PLATFORMS.find((x) => x.id === e.target.value);
              if (pl) void run([{ op: "set_output", width: pl.width, height: pl.height, fit: pl.fit }]);
            }}
          >
            {!platform && (
              <option value="">
                {out.width}×{out.height}
              </option>
            )}
            {PLATFORMS.map((pl) => (
              <option key={pl.id} value={pl.id}>
                {pl.label}
              </option>
            ))}
          </select>
        </label>
        <label className="insp-row">
          <span className="field-label">Khung hình/giây</span>
          <select
            value={fpsIndex}
            onChange={(e) => {
              const f = FPS_CHOICES[Number(e.target.value)];
              if (f) void run([{ op: "set_output", fps: f.fps }]);
            }}
          >
            {fpsIndex === -1 && <option value={-1}>{(out.fps.num / out.fps.den).toFixed(3)}</option>}
            {FPS_CHOICES.map((f, i) => (
              <option key={f.label} value={i}>
                {f.label}
              </option>
            ))}
          </select>
        </label>
        <label className="insp-row" title={FIT_CHOICES.find((f) => f.fit === fit)?.hint}>
          <span className="field-label">Hình khác tỷ lệ</span>
          <select value={fit} onChange={(e) => void run([{ op: "set_output", fit: e.target.value as Fit }])}>
            {FIT_CHOICES.map((f) => (
              <option key={f.fit} value={f.fit}>
                {f.label}
              </option>
            ))}
          </select>
        </label>
        {fit === "cover" && <Readout>Chọn một clip để chỉnh vị trí khung của clip đó.</Readout>}
        {warning && <div className="error">{warning}</div>}
      </Section>
    </>
  );
}
