// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import React from "react";
import { AbsoluteFill, Audio, interpolate, Sequence, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import narration from "./narration.json";
import * as S from "./scenes";
import { SceneLen, T } from "./ui";
import voice from "./voice-durations.json";

export const FPS = 30;

type Scene = [string, React.FC, number];

/** The full video: scene order with a minimum length (s). With a voice-over each scene stays until its line is done. */
export const FULL: Scene[] = [
  ["intro", S.Intro, 8],
  ["import", S.Import, 9],
  ["brief", S.Brief, 8],
  ["options", S.Options, 10],
  ["twostorey", S.TwoStorey, 10],
  ["ai", S.Assistant, 11],
  ["aiwhy", S.AiWhy, 10],
  ["threed", S.ThreeD, 10],
  ["facades", S.Facades, 9],
  ["reveal", S.Reveal, 10],
  ["renders", S.Renders, 13],
  ["walk", S.Walk, 8],
  ["drawings", S.Drawings, 10],
  ["estimate", S.Estimate, 10],
  ["checks", S.Checks, 11],
  ["bim", S.Bim, 11],
  ["local", S.Local, 8],
  ["outro", S.Outro, 6],
];

/** The 60-second LinkedIn cut: the strongest moments, short lines. */
export const HIGHLIGHTS: Scene[] = [
  ["intro", S.Intro, 5],
  ["options", S.Options, 5],
  ["ai", S.Assistant, 4.6],
  ["threed", S.ThreeD, 4],
  ["facades", S.Facades, 4.6],
  ["reveal", S.Reveal, 6.5],
  ["renders", S.Renders, 5.6],
  ["drawings", S.Drawings, 4.4],
  ["estimate", S.Estimate, 4.2],
  ["checks", S.Checks, 4.6],
  ["local", S.Local, 4.4],
  ["outro", S.Outro, 4.6],
];

type Line = { file: string; seconds: number };
const VOICE = voice as Record<string, Record<string, Line>>;
const TEXT = narration as Record<string, Record<string, string>>;

type Cut = { scenes: Scene[]; set: "full" | "highlights"; withVoice: boolean; fade: number; pad: number };
export const CUTS = {
  voice: { scenes: FULL, set: "full", withVoice: true, fade: 14, pad: 1.4 } as Cut,
  music: { scenes: FULL, set: "full", withVoice: false, fade: 14, pad: 1.4 } as Cut,
  linkedin: { scenes: HIGHLIGHTS, set: "highlights", withVoice: true, fade: 10, pad: 0.9 } as Cut,
};

export const timeline = (c: Cut) => {
  let at = 0;
  return c.scenes.map(([id, C, min]) => {
    const line = VOICE[c.set]?.[id];
    const len = Math.round((c.withVoice && line ? Math.max(min, line.seconds + c.pad) : min) * FPS);
    const item = { id, C, from: at, len, line, text: TEXT[c.set]?.[id] ?? "" };
    at += len - c.fade; // scenes overlap by a short cross-fade
    return item;
  });
};

export const totalFrames = (c: Cut) => {
  const t = timeline(c);
  const last = t[t.length - 1];
  return last.from + last.len;
};

const Fade: React.FC<{ len: number; fade: number; children: React.ReactNode }> = ({ len, fade, children }) => {
  const f = useCurrentFrame();
  const o = interpolate(f, [0, fade, len - fade, len], [0, 1, 1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return <SceneLen.Provider value={len}><AbsoluteFill style={{ opacity: o }}>{children}</AbsoluteFill></SceneLen.Provider>;
};

const Music: React.FC<{ base: number }> = ({ base }) => {
  const { durationInFrames } = useVideoConfig();
  return (
    <Audio src={staticFile("music.wav")} volume={(f) => interpolate(f, [0, 45, durationInFrames - 60, durationInFrames], [0, base, base, 0],
      { extrapolateLeft: "clamp", extrapolateRight: "clamp" })} />
  );
};

const Film: React.FC<{ cut: Cut }> = ({ cut }) => (
  <AbsoluteFill style={{ background: T.paper }}>
    <Music base={cut.withVoice ? 0.16 : 0.42} />
    {timeline(cut).map(({ id, C, from, len, line }, i) => (
      <Sequence key={id} from={from} durationInFrames={len} name={id} style={{ zIndex: i }}>
        <Fade len={len} fade={cut.fade}><C /></Fade>
        {cut.withVoice && line && (
          <Sequence from={8} name={`${id} voice`}>
            <Audio src={staticFile(line.file)} />
          </Sequence>
        )}
      </Sequence>
    ))}
  </AbsoluteFill>
);

export const CivilPlanVoice: React.FC = () => <Film cut={CUTS.voice} />;
export const CivilPlanMusic: React.FC = () => <Film cut={CUTS.music} />;

/** 4:5 for the LinkedIn feed: the 16:9 scene in the middle, the spoken line as a big caption above
 * (most people watch muted), the brand and a progress bar below. */
const Caption: React.FC<{ text: string; len: number }> = ({ text, len }) => {
  const f = useCurrentFrame();
  const a = interpolate(f, [4, 16, len - 10, len], [0, 1, 1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return (
    <div style={{ position: "absolute", left: 70, right: 70, top: 150, height: 210, display: "flex", alignItems: "center", opacity: a,
      transform: `translateY(${(1 - a) * 14}px)` }}>
      <div style={{ fontFamily: T.serif, fontSize: 52, lineHeight: 1.14, color: T.ink }}>{text}</div>
    </div>
  );
};

export const CivilPlanLinkedIn: React.FC = () => {
  const f = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const cut = CUTS.linkedin;
  const t = timeline(cut);
  const k = 1080 / 1920;
  return (
    <AbsoluteFill style={{ background: T.paper, fontFamily: T.sans }}>
      <AbsoluteFill style={{ backgroundImage: `linear-gradient(${T.grid} 1px, transparent 1px), linear-gradient(90deg, ${T.grid} 1px, transparent 1px)`, backgroundSize: "24px 24px" }} />
      <div style={{ position: "absolute", left: 70, top: 72, display: "flex", alignItems: "center", gap: 14 }}>
        <div style={{ width: 46, height: 46, borderRadius: 11, background: T.ink, display: "grid", placeItems: "center" }}>
          <svg width="26" height="26" viewBox="0 0 20 20" fill="none" stroke={T.terra} strokeWidth="2"><path d="M3 17V8l7-5 7 5v9H3zM3 12h14M10 12v5" /></svg>
        </div>
        <div style={{ fontFamily: T.mono, fontSize: 22, letterSpacing: "0.16em", color: T.terra, fontWeight: 700 }}>CIVILPLAN · PLAN TO 3D</div>
      </div>
      {t.map(({ id, text, from, len }) => (
        <Sequence key={id + "-cap"} from={from} durationInFrames={len}><Caption text={text} len={len} /></Sequence>
      ))}
      <div style={{ position: "absolute", left: 0, top: 400, width: 1080, height: 1080 * (1080 / 1920), overflow: "hidden",
        boxShadow: "0 18px 50px rgba(60,45,25,.18)", borderTop: "1px solid rgba(30,36,34,.15)", borderBottom: "1px solid rgba(30,36,34,.15)" }}>
        <div style={{ width: 1920, height: 1080, transform: `scale(${k})`, transformOrigin: "0 0" }}>
          <Film cut={cut} />
        </div>
      </div>
      <div style={{ position: "absolute", left: 70, right: 70, top: 1080, fontSize: 30, color: T.ink2, lineHeight: 1.4 }}>
        Import · design · check · estimate · render.<br />Offline, on <b style={{ color: T.ink }}>Mac and Windows</b>.
      </div>
      <div style={{ position: "absolute", left: 70, right: 70, bottom: 70, height: 6, background: "rgba(30,36,34,.1)", borderRadius: 3 }}>
        <div style={{ width: `${(f / durationInFrames) * 100}%`, height: "100%", background: T.terra, borderRadius: 3 }} />
      </div>
    </AbsoluteFill>
  );
};
