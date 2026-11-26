"use client";

import { useState } from "react";

import { api, errorMessage, type TimelineState } from "@/lib/api";
import { formatMs } from "@/lib/timeline-math";

type Range = { start_ms: number; end_ms: number };

type Props = {
  projectId: string;
  version: number;
  /** assets in the timeline that have no speech analysis yet */
  pending: string[];
  onPreview: (ranges: Range[]) => void;
  onApplied: (state: TimelineState) => void;
  onError: (msg: string) => void;
  onClose: () => void;
};

/** Rule-based automatic silence cut: preview first, then apply as one undoable version. */
export default function SilenceCutBar(p: Props) {
  const [minSilence, setMinSilence] = useState("0.6");
  const [padding, setPadding] = useState("150");
  const [plan, setPlan] = useState<{ count: number; removed: number; version: number } | null>(null);
  const [busy, setBusy] = useState(false);

  const rule = { min_silence_ms: Math.round(parseFloat(minSilence) * 1000), padding_ms: parseInt(padding, 10) };

  async function call(dryRun: boolean) {
    setBusy(true);
    try {
      const { data, error } = await api.POST("/api/projects/{project_id}/timeline/silence-cut", {
        params: { path: { project_id: p.projectId } },
        body: { base_version: p.version, rule, dry_run: dryRun },
      });
      if (!data) {
        p.onError(errorMessage(error));
        return;
      }
      if (dryRun) {
        setPlan({ count: data.ranges.length, removed: data.removed_ms, version: p.version });
        p.onPreview(data.ranges);
      } else if (data.state) {
        p.onApplied(data.state);
        p.onPreview([]);
        setPlan(null);
      }
    } finally {
      setBusy(false);
    }
  }

  const stale = plan !== null && plan.version !== p.version;
  const blocked = p.pending.length > 0;

  return (
    <div className="tl-tools" style={{ background: "var(--panel-2)" }}>
      <strong>Tự cắt khoảng lặng</strong>
      <label className="row">
        bỏ quãng nghỉ dài hơn
        <input value={minSilence} onChange={(e) => setMinSilence(e.target.value)} style={{ width: 56 }} />
        giây
      </label>
      <label className="row">
        chừa lại
        <input value={padding} onChange={(e) => setPadding(e.target.value)} style={{ width: 56 }} />
        ms sát lời nói
      </label>
      <button disabled={busy || blocked} onClick={() => call(true)}>
        Xem trước
      </button>
      <button
        className="primary"
        disabled={busy || blocked || !plan || stale || plan.count === 0}
        onClick={() => call(false)}
      >
        Áp dụng
      </button>
      {blocked && <span className="muted">Đang chờ phân tích lời nói cho {p.pending.length} file…</span>}
      {plan && !stale && (
        <span className="muted">
          {plan.count === 0
            ? "Không có quãng nghỉ nào đủ dài."
            : `${plan.count} đoạn, bỏ ${formatMs(plan.removed)} (vùng gạch đỏ). Hoàn tác được bằng Ctrl+Z.`}
        </span>
      )}
      {stale && <span className="muted">Timeline đã đổi — bấm Xem trước lại.</span>}
      <span style={{ flex: 1 }} />
      <span className="muted">
        <span className="tl-legend" style={{ background: "rgba(0,0,0,.6)" }} />
        im lặng
        <span className="tl-legend" style={{ borderLeft: "1px dashed #fff", marginLeft: 10 }} />
        chuyển cảnh
      </span>
      <button
        onClick={() => {
          p.onPreview([]);
          p.onClose();
        }}
      >
        Đóng
      </button>
    </div>
  );
}
