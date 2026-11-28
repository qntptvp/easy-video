"use client";

import { useEffect, useState } from "react";

import { api, errorMessage, type Schemas } from "@/lib/api";

// `fixes` is only counted here; the 200 and 422 schemas type it slightly differently
type Glossary = Omit<Schemas["GlossaryOut"], "fixes"> & { fixes: unknown[] };

/** The channel glossary (terms for Whisper + "wrong => right" fixes), saved as plain text. */
export default function GlossaryEditor({
  profileId,
  onSaved,
  onError,
}: {
  profileId?: string | null; // the open project's channel profile (each has its own glossary)
  onSaved: () => void;
  onError: (msg: string, kind?: "error" | "info") => void;
}) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<Glossary | null>(null);
  const [text, setText] = useState("");
  const [errors, setErrors] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open || data) return;
    void api
      .GET("/api/glossary", { params: { query: { profile_id: profileId ?? undefined } } })
      .then(({ data: d, error }) => {
        if (d) {
          setData(d);
          setText(d.text);
        } else onError(errorMessage(error));
      });
  }, [open, data, onError, profileId]);

  async function save() {
    setBusy(true);
    try {
      const {
        data: d,
        error,
        response,
      } = await api.PUT("/api/glossary", {
        params: { query: { profile_id: profileId ?? undefined } },
        body: { text },
      });
      if (d) {
        setData(d);
        setErrors([]);
        onError(`Đã lưu từ điển: ${d.terms.length} từ, ${d.fixes.length} luật sửa. Chép lại video để áp dụng.`, "info");
        onSaved();
      } else if (response.status === 422) {
        setErrors((error as unknown as { errors?: string[] }).errors ?? []);
      } else onError(errorMessage(error));
    } finally {
      setBusy(false);
    }
  }

  const dirty = data !== null && (text !== data.text || !data.saved);

  return (
    <div className="transcript-source">
      <button className="glossary-toggle" onClick={() => setOpen((o) => !o)}>
        {open ? "▾" : "▸"} Từ điển của kênh
        {data?.saved ? ` (${data.terms.length} từ, ${data.fixes.length} luật sửa)` : ""}
      </button>
      {open && data && (
        <div className="glossary">
          <div className="muted" style={{ fontSize: 12 }}>
            Mỗi dòng một từ để Whisper nghe đúng (tên riêng, món ăn…), hoặc một luật sửa <code>sai =&gt; đúng</code>{" "}
            (cùng số từ hai bên), hoặc cách đọc cho giọng đọc <code>chữ ~&gt; cách đọc</code> (chỉ đổi lời đọc, phụ đề
            giữ nguyên). Dòng bắt đầu bằng # là ghi chú.
            {!data.saved && " Đây là gợi ý, chưa được dùng cho tới khi bấm Lưu."}
          </div>
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={10} spellCheck={false} />
          {errors.map((e) => (
            <div key={e} className="error" style={{ fontSize: 12 }}>
              {e}
            </div>
          ))}
          {data.hotwords_chars > 600 && (
            <div className="muted" style={{ fontSize: 12 }}>
              Từ điển dài: Whisper chỉ nhận khoảng 220 token đầu, phần sau có thể bị bỏ qua.
            </div>
          )}
          <div className="row">
            <button className="primary" disabled={busy || !dirty} onClick={() => void save()}>
              Lưu
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
