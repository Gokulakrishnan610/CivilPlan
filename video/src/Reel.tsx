// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import React from "react";
import { AbsoluteFill, Audio, Easing, Img, interpolate, OffthreadVideo, Sequence, staticFile, useCurrentFrame, useVideoConfig } from "remotion";

/** Instagram reel (9:16): real footage only. Screen recordings of the app in use, the Cycles renders and
 * the recorded walkthrough, cut on the beat of a 112 BPM track. Short bold captions in the upper third
 * (Instagram's buttons cover the bottom and the right edge). Separate from the three earlier videos. */

const FPS = 30;
const BEAT = 60 / 112; // s
const b = (n: number) => Math.round(n * BEAT * FPS); // beats → frames
const SANS = '"Avenir Next", "Helvetica Neue", Arial, sans-serif';
const TERRA = "#E0632F";

const Caption: React.FC<{ top?: React.ReactNode; big: React.ReactNode; y?: number; dark?: boolean }> = ({ top, big, y = 250, dark }) => {
  const f = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const a = interpolate(f, [2, 10], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.out(Easing.cubic) });
  const out = interpolate(f, [durationInFrames - 5, durationInFrames], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const col = dark ? "#1E2422" : "#fff";
  return (
    <div style={{ position: "absolute", left: 70, right: 120, top: y, opacity: a * out, transform: `translateY(${(1 - a) * 24}px)`, fontFamily: SANS, color: col,
      textShadow: dark ? "none" : "0 2px 24px rgba(0,0,0,.45)" }}>
      {top && <div style={{ fontSize: 34, fontWeight: 600, letterSpacing: "0.02em", color: dark ? TERRA : "#FFD9C4", marginBottom: 12 }}>{top}</div>}
      <div style={{ fontSize: 92, fontWeight: 800, lineHeight: 1.02, letterSpacing: "-0.02em" }}>{big}</div>
    </div>
  );
};

/** A full-bleed still with a slow push-in (or pull-out). */
const Still: React.FC<{ src: string; from?: number; to?: number; ox?: string }> = ({ src, from = 1.0, to = 1.12, ox = "50%" }) => {
  const f = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const k = interpolate(f, [0, durationInFrames], [from, to]);
  return (
    <AbsoluteFill style={{ background: "#111" }}>
      <Img src={staticFile(src)} style={{ width: "100%", height: "100%", objectFit: "cover", objectPosition: `${ox} 50%`, transform: `scale(${k})`, transformOrigin: `${ox} 55%` }} />
      <AbsoluteFill style={{ background: "linear-gradient(180deg, rgba(0,0,0,.42) 0%, rgba(0,0,0,0) 38%, rgba(0,0,0,0) 70%, rgba(0,0,0,.35) 100%)" }} />
    </AbsoluteFill>
  );
};

/** A screen recording, zoomed into the part that matters, panning between two focus points. */
const Screen: React.FC<{ src: string; start: number; rate: number; zoom: number; fx: [number, number]; fy: [number, number] }> = ({ src, start, rate, zoom, fx, fy }) => {
  const f = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const t = interpolate(f, [0, durationInFrames], [0, 1], { easing: Easing.inOut(Easing.quad) });
  const cx = fx[0] + (fx[1] - fx[0]) * t, cy = fy[0] + (fy[1] - fy[0]) * t; // focus in recording px (1440x900)
  const BAND = 470; // the caption band on top; the recording plays below it
  const H = 1920 - BAND;
  const scale = (H / 900) * zoom;
  const w = 1440 * scale, h = 900 * scale;
  const left = Math.min(0, Math.max(1080 - w, 540 - cx * scale));
  const top = Math.min(0, Math.max(H - h, H / 2 - cy * scale));
  return (
    <AbsoluteFill style={{ background: "#F3EEE4" }}>
      <div style={{ position: "absolute", left: 0, top: BAND, width: 1080, height: H, overflow: "hidden", borderTop: "2px solid rgba(30,36,34,.12)" }}>
        <OffthreadVideo src={staticFile(src)} startFrom={Math.round(start * FPS)} playbackRate={rate} muted
          style={{ position: "absolute", left, top, width: w, height: h }} />
        <div style={{ position: "absolute", inset: 0, boxShadow: "inset 0 18px 30px -18px rgba(0,0,0,.25)" }} />
      </div>
    </AbsoluteFill>
  );
};

const Clip: React.FC<{ from: number; len: number; children: React.ReactNode }> = ({ from, len, children }) => (
  <Sequence from={from} durationInFrames={len}>{children}</Sequence>
);

export const REEL_FRAMES = b(62);

export const CivilPlanReel: React.FC = () => {
  const f = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  // beat grid (in beats): hook 0-8, brief 8-18, 3D 18-26, AI 26-34, renders 34-46, walk 46-52, end 52-62
  const rooms: [string, string, string?][] = [["renders/living.png", "Living"], ["renders/kitchen.png", "Kitchen", "40%"], ["renders/master-bedroom.png", "Master bedroom"],
    ["renders/lounge.png", "Family lounge"], ["renders/living-night.png", "Living · night"], ["renders/aerial-cut-away.png", "Both floors", "55%"]];
  return (
    <AbsoluteFill style={{ background: "#111" }}>
      <Audio src={staticFile("music-reel.wav")} volume={(fr) => interpolate(fr, [0, 12, durationInFrames - 30, durationInFrames], [0, 0.9, 0.9, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" })} />

      <Clip from={0} len={b(4)}><Still src="renders/front-night.png" from={1.18} to={1.06} ox="42%" /><Caption top="A 40×60 east-facing plot" big={<>From a<br />brief…</>} /></Clip>
      <Clip from={b(4)} len={b(4)}><Still src="renders/front-golden.png" from={1.05} to={1.16} ox="42%" /><Caption top="…to a house you can walk into" big={<>in minutes.</>} /></Clip>

      <Clip from={b(8)} len={b(10)}>
        <Screen src="rec/brief.webm" start={3.2} rate={2.4} zoom={1.0} fx={[560, 720]} fy={[150, 620]} />
        <Caption dark top="Type it like a client says it" big={<>4 plans in<br />5 seconds.</>} y={110} />
      </Clip>

      <Clip from={b(18)} len={b(8)}>
        <Screen src="rec/model.webm" start={12.5} rate={1.8} zoom={1.05} fx={[480, 520]} fy={[420, 440]} />
        <Caption dark top="Setbacks · NBC sizes · Vastu" big={<>Every edit,<br />in 3D.</>} y={110} />
      </Clip>

      <Clip from={b(26)} len={b(8)}>
        <Screen src="rec/ai.webm" start={2.8} rate={1.9} zoom={1.45} fx={[1150, 1210]} fy={[260, 200]} />
        <Caption dark top="See the cost before you apply" big={<>Change it in<br />plain words.</>} y={110} />
      </Clip>

      {rooms.map(([src, label, ox], i) => (
        <Clip key={src} from={b(34 + i * 2)} len={b(2)}>
          <Still src={src} from={1.08} to={1.0} ox={ox ?? "50%"} />
          {i === 0 && <Caption top="Rendered on an 8 GB laptop" big={<>Photo-real.<br />Offline.</>} />}
          <div style={{ position: "absolute", left: 70, bottom: 330, fontFamily: SANS, fontSize: 36, fontWeight: 600, color: "#fff", textShadow: "0 2px 18px rgba(0,0,0,.5)" }}>{label}</div>
        </Clip>
      ))}

      <Clip from={b(46)} len={b(6)}>
        <AbsoluteFill style={{ background: "#000" }}>
          <OffthreadVideo src={staticFile("renders/walkthrough.mp4")} startFrom={30 * 6} muted style={{ width: "100%", height: "100%", objectFit: "cover" }} />
        </AbsoluteFill>
        <Caption big={<>Walk through it.</>} top="Every room, both floors" />
      </Clip>

      <Clip from={b(52)} len={b(10)}>
        <Still src="renders/front-golden.png" from={1.12} to={1.2} ox="42%" />
        <AbsoluteFill style={{ background: "rgba(16,18,17,.55)" }} />
        <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", fontFamily: SANS, color: "#fff", textAlign: "center" }}>
          {(() => {
            const a = interpolate(f - b(52), [4, 18], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.out(Easing.cubic) });
            return (
              <div style={{ opacity: a, transform: `translateY(${(1 - a) * 30}px)` }}>
                <div style={{ width: 120, height: 120, borderRadius: 30, background: "#1E2422", display: "grid", placeItems: "center", margin: "0 auto 34px" }}>
                  <svg width="66" height="66" viewBox="0 0 20 20" fill="none" stroke={TERRA} strokeWidth="2"><path d="M3 17V8l7-5 7 5v9H3zM3 12h14M10 12v5" /></svg>
                </div>
                <div style={{ fontSize: 112, fontWeight: 800, letterSpacing: "-0.02em" }}>CivilPlan</div>
                <div style={{ fontSize: 44, fontWeight: 500, marginTop: 14, opacity: 0.92 }}>From drawing to walkable house.</div>
                <div style={{ fontSize: 32, fontWeight: 600, marginTop: 46, color: "#FFD9C4", letterSpacing: "0.04em" }}>Mac · Windows · runs offline</div>
              </div>
            );
          })()}
        </AbsoluteFill>
      </Clip>
    </AbsoluteFill>
  );
};
