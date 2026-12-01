"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

import { frameRect, type Fit } from "@/lib/platforms";

/**
 * The output frame inside the preview area: same aspect ratio as the render, centred, so what
 * you see is what gets rendered. With fit="blur" a canvas behind the videos shows a blurred,
 * cropped copy of the playing picture (like the render's background).
 */
export default function PreviewFrame({
  outputWidth,
  outputHeight,
  fit,
  videos,
  safeArea = false,
  children,
}: {
  outputWidth: number;
  outputHeight: number;
  fit: Fit;
  videos: React.RefObject<HTMLVideoElement | null>[];
  /** vertical video: shade where the YouTube Shorts player covers the picture */
  safeArea?: boolean;
  children: ReactNode;
}) {
  const boxRef = useRef<HTMLDivElement>(null);
  const [box, setBox] = useState({ w: 0, h: 0 });
  useEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setBox({ w: el.clientWidth, h: el.clientHeight }));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const r = frameRect(box.w, box.h, outputWidth, outputHeight);

  return (
    <div ref={boxRef} className="preview-box">
      <div className="preview-frame" style={{ left: r.left, top: r.top, width: r.width, height: r.height }}>
        {fit === "blur" && <BlurBackdrop videos={videos} aspect={outputHeight / outputWidth} />}
        {children}
        {safeArea && outputHeight > outputWidth && (
          <div className="safe-area" aria-hidden="true">
            <span>vùng an toàn</span>
          </div>
        )}
      </div>
    </div>
  );
}

/** Draws the visible video into a small canvas ~12 times a second, blurred and scaled up by CSS. */
function BlurBackdrop({ videos, aspect }: { videos: React.RefObject<HTMLVideoElement | null>[]; aspect: number }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    let raf = 0;
    let last = 0;
    const draw = (t: number) => {
      raf = requestAnimationFrame(draw);
      if (t - last < 80) return;
      last = t;
      const c = canvasRef.current;
      const ctx = c?.getContext("2d");
      const v = videos.map((r) => r.current).find((el) => el && el.style.visibility !== "hidden" && el.videoWidth);
      if (!c || !ctx || !v) return;
      // cover-crop the video into the canvas (the canvas has the frame's aspect ratio)
      const s = Math.max(c.width / v.videoWidth, c.height / v.videoHeight);
      const w = v.videoWidth * s;
      const h = v.videoHeight * s;
      ctx.drawImage(v, (c.width - w) / 2, (c.height - h) / 2, w, h);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [videos]);
  // small backing size: cheap to draw, and the CSS blur hides the pixels
  const w = 64;
  return <canvas ref={canvasRef} className="preview-blur" width={w} height={Math.max(2, Math.round(w * aspect))} />;
}
