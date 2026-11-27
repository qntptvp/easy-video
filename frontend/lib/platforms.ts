/** Output presets per platform (frame size + default fit) and frame-rate choices. Pure. */

export type Fit = "contain" | "cover" | "blur";

export type Platform = {
  id: string;
  label: string;
  width: number;
  height: number;
  fit: Fit; // default when switching to this platform
  maxMs?: number; // platform length limit worth a warning
  note?: string;
};

export const PLATFORMS: Platform[] = [
  { id: "youtube", label: "YouTube 16:9 (1080p)", width: 1920, height: 1080, fit: "contain" },
  { id: "youtube1440", label: "YouTube 16:9 (1440p)", width: 2560, height: 1440, fit: "contain" },
  { id: "youtube4k", label: "YouTube 16:9 (4K)", width: 3840, height: 2160, fit: "contain" },
  {
    id: "vertical",
    label: "Shorts / TikTok / Reels 9:16",
    width: 1080,
    height: 1920,
    fit: "blur",
    maxMs: 180_000,
    note: "Shorts và Reels tối đa 3 phút (TikTok cho dài hơn)",
  },
  { id: "ig45", label: "Instagram bài đăng 4:5", width: 1080, height: 1350, fit: "blur" },
  { id: "square", label: "Vuông 1:1", width: 1080, height: 1080, fit: "blur" },
  { id: "hd720", label: "720p 16:9", width: 1280, height: 720, fit: "contain" },
];

export const FPS_CHOICES = [
  { label: "25", fps: { num: 25, den: 1 } },
  { label: "29.97", fps: { num: 30000, den: 1001 } },
  { label: "30", fps: { num: 30, den: 1 } },
  { label: "60", fps: { num: 60, den: 1 } },
];

export const FIT_CHOICES: { fit: Fit; label: string; hint: string }[] = [
  { fit: "contain", label: "Giữ nguyên hình (viền đen)", hint: "Thấy toàn bộ hình, thừa chỗ thì viền đen" },
  { fit: "cover", label: "Phóng to, cắt hai bên", hint: "Đầy khung; chỉnh vị trí cắt theo từng clip" },
  { fit: "blur", label: "Nền mờ", hint: "Thấy toàn bộ hình, chỗ thừa là chính hình đó làm mờ" },
];

export function platformOf(o: { width: number; height: number }): Platform | undefined {
  return PLATFORMS.find((p) => p.width === o.width && p.height === o.height);
}

/** Text of a length warning for the platform, or null. */
export function lengthWarning(p: Platform | undefined, durationMs: number): string | null {
  if (!p?.maxMs || durationMs <= p.maxMs) return null;
  const min = Math.floor(durationMs / 60_000);
  const sec = Math.round((durationMs % 60_000) / 1000);
  return `Video dài ${min} phút ${sec} giây — ${p.note ?? "quá giới hạn của nền tảng"}.`;
}

/**
 * Where the output frame sits inside a `boxW`×`boxH` area (letterboxed, centred), so the preview
 * shows exactly what the render will contain.
 */
export function frameRect(boxW: number, boxH: number, outW: number, outH: number) {
  const scale = Math.min(boxW / outW, boxH / outH) || 0;
  const width = outW * scale;
  const height = outH * scale;
  return { left: (boxW - width) / 2, top: (boxH - height) / 2, width, height };
}
