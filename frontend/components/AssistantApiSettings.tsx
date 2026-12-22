"use client";

import { useEffect, useState } from "react";

import { api, errorMessage, type Schemas } from "@/lib/api";

type Llm = Schemas["AgentLLMOut"];
type Format = NonNullable<Llm["format"]>;

// the key goes to that address with every message: only this page may change it (decision 0020)
const H = { "X-EasyVideo": "settings" };

/**
 * The assistant through an OpenAI/Anthropic-compatible API (a local proxy, Gemini, OpenAI…),
 * next to Claude Code. Address, format and model are shown; the key never comes back.
 */
export default function AssistantApiSettings() {
  const [cfg, setCfg] = useState<Llm | null>(null);
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [format, setFormat] = useState<Format>("openai");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  // suggestions for the model field, from the saved API's own list
  const [models, setModels] = useState<string[]>([]);
  const loadModels = () =>
    void api.GET("/api/agent/llm/models", { headers: H }).then(({ data }) => setModels(data?.models ?? []));

  const show = (c: Llm) => {
    setCfg(c);
    setBaseUrl(c.base_url ?? "");
    setModel(c.model ?? "");
    setFormat(c.format ?? "openai");
    setKey("");
  };

  useEffect(() => {
    void api.GET("/api/agent/llm").then(({ data }) => {
      if (!data) return;
      show(data);
      if (data.configured) loadModels();
    });
  }, []);

  const persist = async () => {
    const { data, error } = await api.PUT("/api/agent/llm", {
      body: { base_url: baseUrl, model, format, api_key: key ? key : null },
      headers: H,
    });
    if (data) {
      show(data);
      loadModels();
    }
    return { data, error };
  };

  const save = async () => {
    setBusy(true);
    setNote(null);
    const { data, error } = await persist();
    setBusy(false);
    if (data) setNote("Đã lưu. Trong khung chat, chọn model “API” để dùng; model ở đây là mặc định.");
    else setNote(errorMessage(error));
  };

  const test = async () => {
    setBusy(true);
    setNote("Đang lưu và hỏi thử…");
    const { data: saved, error: saveErr } = await persist();
    if (!saved) {
      setBusy(false);
      setNote(errorMessage(saveErr));
      return;
    }
    const { data, error } = await api.POST("/api/agent/llm/test", { headers: H });
    setBusy(false);
    if (!data) setNote(errorMessage(error));
    else if (data.ok) setNote(`Trả lời được sau ${data.seconds} giây: “${data.reply}”`);
    else setNote(`Không được: ${data.error}`);
  };

  // removing the key is not undoable: confirm
  const remove = async () => {
    if (!window.confirm("Xoá cài đặt trợ lý qua API, cả key đã lưu?")) return;
    setBusy(true);
    const { error } = await api.DELETE("/api/agent/llm", { headers: H });
    setBusy(false);
    if (error) setNote(errorMessage(error));
    else {
      show({ configured: false, has_key: false, format: "openai" });
      setModels([]);
      setNote("Đã xoá.");
    }
  };

  return (
    <section className="card llm-card" aria-labelledby="llm-title">
      <h2 id="llm-title">Trợ lý qua API</h2>
      <p className="muted">
        Dùng một model qua API kiểu OpenAI hoặc Anthropic /v1/messages (proxy trên máy, Gemini, OpenAI…) thay cho Claude
        Code trong khung chat. Trợ lý vẫn chỉ có các thao tác của app, nhưng không tra web được. Nội dung trò chuyện và
        ảnh khung hình được gửi tới địa chỉ này.
      </p>
      <form
        className="llm-form"
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <label htmlFor="llm-format">Chuẩn API</label>
        <select id="llm-format" name="format" value={format} onChange={(e) => setFormat(e.target.value as Format)}>
          <option value="openai">OpenAI (/chat/completions)</option>
          <option value="anthropic">Anthropic (/v1/messages)</option>
        </select>
        <label htmlFor="llm-url">Địa chỉ</label>
        <input
          id="llm-url"
          name="base_url"
          type="url"
          inputMode="url"
          autoComplete="off"
          spellCheck={false}
          placeholder="http://localhost:20127/v1…"
          value={baseUrl}
          onChange={(e) => setBaseUrl(e.target.value)}
          required
        />
        <label htmlFor="llm-model">Model</label>
        <input
          id="llm-model"
          name="model"
          autoComplete="off"
          spellCheck={false}
          placeholder="gemini-4-flash…"
          list="llm-models"
          value={model}
          onChange={(e) => setModel(e.target.value)}
          required
        />
        <datalist id="llm-models">
          {models.map((m) => (
            <option key={m} value={m} />
          ))}
        </datalist>
        <label htmlFor="llm-key">Key</label>
        <input
          id="llm-key"
          name="api_key"
          type="password"
          autoComplete="off"
          placeholder={cfg?.has_key ? "đã lưu (để trống: giữ nguyên)" : "để trống nếu không cần"}
          value={key}
          onChange={(e) => setKey(e.target.value)}
        />
        <div className="row llm-actions">
          <button type="submit" className="primary" disabled={busy || !baseUrl.trim() || !model.trim()}>
            Lưu
          </button>
          <button type="button" disabled={busy || !baseUrl.trim() || !model.trim()} onClick={() => void test()}>
            Thử kết nối
          </button>
          {cfg?.configured && (
            <button type="button" className="danger" disabled={busy} onClick={() => void remove()}>
              Xoá
            </button>
          )}
        </div>
      </form>
      {note && (
        <p className="muted" role="status" aria-live="polite">
          {note}
        </p>
      )}
    </section>
  );
}
