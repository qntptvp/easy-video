"use client";

import { useState } from "react";

import { api, errorMessage, type TimelineState } from "@/lib/api";
import { formatMs } from "@/lib/timeline-math";

type Range = { start_ms: number; end_ms: number };

type Props = {
  projectId: string;
  version: number;
  onPreview: (ranges: Range[]) => void;
  onApplied: (state: TimelineState) => void;
  onError: (msg: string) => void;
  onClose: () => void;
};

const DEFAULT_WORDS = "ừ, ừm, ờ, ờm, ơ, ư, hừm, um, uh, uhm, hmm, mm";

/** Cut filler words found in the transcripts: preview first, then apply as one undoable version. */
export default function FillerCutBar(p: Props) {
  const [words, setWords] = useState(DEFAULT_WORDS);
  const [padding, setPadding] = useState("40");
  const [plan, setPlan] = useState<{ count: number; removed: number; version: number } | null>(null);
  const [busy, setBusy] = useState(false);

  const list = words
    .split(",")
    .map((w) => w.trim())
    .filter(Boolean);
  const rule = { words: list, padding_ms: parseInt(padding, 10) || 0 };

  async function call(dryRun: boolean) {
    setBusy(true);
    try {
      const { data, error } = await api.POST("/api/projects/{project_id}/timeline/filler-cut", {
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

  return (
    <div className="tl-tools" style={{ background: "var(--panel-2)" }}>
      <strong>Bỏ tiếng đệm</strong>
      <label className="row" title="Các từ sẽ bị cắt, cách nhau bằng dấu phẩy. Không có à/a vì thường là từ thật">
        từ
        <input value={words} onChange={(e) => setWords(e.target.value)} style={{ width: 260 }} />
      </label>
      <label className="row">
        cắt rộng thêm
        <input value={padding} onChange={(e) => setPadding(e.target.value)} style={{ width: 48 }} />
        ms
      </label>
      <button disabled={busy || !list.length} onClick={() => call(true)}>
        Xem trước
      </button>
      <button className="primary" disabled={busy || !plan || stale || plan.count === 0} onClick={() => call(false)}>
        Áp dụng
      </button>
      {plan && !stale && (
        <span className="muted">
          {plan.count === 0
            ? "Không thấy tiếng đệm nào."
            : `${plan.count} chỗ, bỏ ${formatMs(plan.removed)} (vùng gạch đỏ). Hoàn tác được bằng Ctrl+Z.`}
        </span>
      )}
      {stale && <span className="muted">Timeline đã đổi — bấm Xem trước lại.</span>}
      <span style={{ flex: 1 }} />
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
