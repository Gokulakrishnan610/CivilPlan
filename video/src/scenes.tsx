// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import React from "react";
import { AbsoluteFill, Img, interpolate, OffthreadVideo, staticFile, useCurrentFrame } from "remotion";
import stats from "../public/data/stats.json";
import { Chips, DrawnPlan, Frame, Heading, Points, Sheet, Stat, T, Window, ease, useIn, useLen } from "./ui";

const fadeOut = (f: number, total: number, n = 12) => interpolate(f, [total - n, total], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });

/** Cover sheet: the generated plan draws itself, then the rendered house appears over it. */
export const Intro: React.FC = () => {
  const f = useCurrentFrame();
  const durationInFrames = useLen();
  const r = useIn(95, 30);
  return (
    <Sheet no="A-000" title="Cover">
      <div style={{ opacity: 1 - r }}><DrawnPlan x={1040} y={170} w={640} start={6} dur={80} /></div>
      <div style={{ position: "absolute", left: 960, top: 120, width: 820, height: 760, opacity: r, transform: `scale(${0.96 + r * 0.04})` }}>
        <Frame src="renders/front-golden.png" x={0} y={40} w={820} h={480} delay={95} label="rendered by CivilPlan" drift={1.08} />
      </div>
      <Heading kicker="CivilPlan · plan to 3D" title={<>From drawing<br />to walkable house.</>} size={92} y={250} w={820}
        sub="Design, check, cost and present Indian homes, on your own computer: Mac or Windows." />
      <div style={{ position: "absolute", left: 96, top: 760, display: "flex", gap: 28, fontFamily: T.mono, fontSize: 18, letterSpacing: "0.1em", color: T.ink2, opacity: useIn(40, 20) * fadeOut(f, durationInFrames) }}>
        {["IMPORT", "DESIGN", "CHECK", "ESTIMATE", "RENDER", "HAND OVER"].map((t, i) => (
          <span key={t} style={{ color: i % 2 ? T.ink2 : T.terra }}>{t}</span>
        ))}
      </div>
    </Sheet>
  );
};

export const Import: React.FC = () => (
  <Sheet no="A-101" title="Import any drawing">
    <Heading kicker="01 · Import" title={<>Start from the drawing<br />you already have.</>} w={640}
      sub="CivilPlan reads walls, doors, windows and room names, and asks you only about what it had to assume." />
    <Chips x={96} y={620} w={640} items={["DXF", "PDF", "Scanned sheet", "Phone photo", "Hand sketch", "DWG", "IFC"]} />
    <Chips x={96} y={790} w={640} tone="sage" delay={60} items={["Nothing is uploaded", "Runs on your computer"]} />
    <Window src="shots/01-home.png" x={800} y={150} w={1010} crop={[340, 20, 1240, 900]} zoom={[0.3, 0.35, 1.08]} />
  </Sheet>
);

export const Brief: React.FC = () => (
  <Sheet no="A-102" title="Design from a brief">
    <Heading kicker="02 · AI design" title={<>Or start from<br />a client's brief.</>} w={560}
      sub="Type it the way it's said. Plot size, facing, BHK, floors, pooja, study, parking, Vastu." />
    <div style={{ position: "absolute", left: 96, top: 640, width: 600, fontFamily: T.mono, fontSize: 24, lineHeight: 1.5, color: T.ink,
      background: T.card, border: `1.5px solid ${T.terra}`, borderRadius: 12, padding: "22px 26px", opacity: useIn(30, 18) }}>
      “40x60 east facing 3BHK G+1 with pooja room, study, car parking and vastu”
    </div>
    <Window src="shots/02-brief.png" x={760} y={170} w={1060} crop={[340, 0, 1240, 640]} zoom={[0.2, 0.3, 1.1]} />
  </Sheet>
);

export const Options: React.FC = () => (
  <Sheet no="A-103" title="Four layouts in seconds">
    <Heading kicker="02 · AI design" title={<>Four plans,<br />in seconds.</>} w={520} />
    <Points x={96} y={430} w={560} items={[
      ["Setbacks for the plot", "stepped by plot width; type your authority's values"],
      ["NBC room sizes", "minimum areas and widths for every room"],
      ["Daylight everywhere", "every habitable room on an outside wall"],
      ["Vastu, if you want it", "kitchen, master and pooja scored by direction"],
    ]} />
    <Window src="shots/04-options.png" x={700} y={210} w={1120} crop={[340, 520, 1240, 560]} zoom={[0.25, 0.4, 1.12]} />
    <Stat value={4} label="layouts per brief" x={700} y={820} delay={40} color={T.terra} />
    <Stat value={5} suffix=" s" label="to lay them out" x={1060} y={820} delay={50} />
    <Stat value={stats.carpet} suffix=" m²" decimals={1} label="carpet, G + 1" x={1360} y={820} delay={60} />
  </Sheet>
);

export const TwoStorey: React.FC = () => (
  <Sheet no="A-104" title="Two storeys, complete">
    <Heading kicker="02 · Ground + first floor" title={<>Two storeys<br />that work.</>} w={520} size={62} />
    <Points x={96} y={420} w={520} items={[
      ["Dog-leg stair", "2.1 × 3.0 m, lined up on both floors"],
      ["Corner toilets", "L-shaped bedrooms keep their window"],
      ["A window in every room", "and a door from the hall or landing"],
    ]} />
    <Window src="shots/10-plan-gf.png" x={640} y={150} w={590} crop={[400, 110, 820, 860]} delay={8} />
    <Window src="shots/11-plan-ff.png" x={1250} y={150} w={590} crop={[400, 110, 820, 860]} delay={18} />
    <div style={{ position: "absolute", left: 640, top: 930, fontFamily: T.mono, fontSize: 18, color: T.ink2, letterSpacing: "0.1em", opacity: useIn(30) }}>GROUND FLOOR</div>
    <div style={{ position: "absolute", left: 1250, top: 930, fontFamily: T.mono, fontSize: 18, color: T.ink2, letterSpacing: "0.1em", opacity: useIn(36) }}>FIRST FLOOR · STAIR SHOWN “DN”</div>
  </Sheet>
);

export const Assistant: React.FC = () => (
  <Sheet no="A-105" title="Edit in plain language">
    <Heading kicker="03 · AI assistant" title={<>Ask. Preview.<br />Apply.</>} w={520} size={68}
      sub="See the change on the plan, with its cost, before anything is saved. One step to undo." />
    <Chips x={96} y={640} w={560} items={["“make the kitchen bigger”", "“swap bedroom 2 and 3”", "“add a pooja room”", "“Kerala look, golden hour”"]} />
    <Window src="shots/15-ai-preview.png" x={680} y={140} w={1150} crop={[420, 20, 1500, 1000]} zoom={[0.85, 0.2, 1.12]} />
  </Sheet>
);

const Card: React.FC<{ x: number; delay: number; kicker: string; title: string; lines: string[]; accent: string }> = ({ x, delay, kicker, title, lines, accent }) => {
  const a = useIn(delay, 20);
  return (
    <div style={{ position: "absolute", left: x, top: 330, width: 520, opacity: a, transform: `translateY(${(1 - a) * 30}px)`, background: T.card,
      border: "1.5px solid rgba(30,36,34,.18)", borderTop: `6px solid ${accent}`, borderRadius: 12, padding: "30px 32px", boxShadow: "0 18px 40px rgba(60,45,25,.12)" }}>
      <div style={{ fontFamily: T.mono, fontSize: 16, letterSpacing: "0.14em", color: accent, fontWeight: 700 }}>{kicker}</div>
      <div style={{ fontFamily: T.serif, fontSize: 40, marginTop: 12 }}>{title}</div>
      {lines.map((l) => <div key={l} style={{ fontSize: 22, color: T.ink2, marginTop: 12, lineHeight: 1.35 }}>· {l}</div>)}
    </div>
  );
};

export const AiWhy: React.FC = () => (
  <Sheet no="A-106" title="AI where it helps">
    <Heading kicker="03 · How the AI is used" title="AI only where it earns its place." w={1500} size={62} />
    <Card x={96} delay={14} kicker="ALWAYS FIRST" title="Built-in reader" accent={T.sage} lines={["exact on clear commands", "instant, offline, free", "never guesses a room"]} />
    <Card x={700} delay={26} kicker="ON YOUR COMPUTER" title="Local model" accent={T.blue} lines={["Ollama · qwen3", "for loosely worded requests", "nothing leaves the computer"]} />
    <Card x={1304} delay={38} kicker="WITH YOUR KEY" title="Claude" accent={T.terra} lines={["Opus, Sonnet or Haiku", "reads free-text briefs", "sees room names and sizes only"]} />
  </Sheet>
);

export const ThreeD: React.FC = () => {
  const f = useCurrentFrame();
  const durationInFrames = useLen();
  const swap = interpolate(f, [durationInFrames * 0.45, durationInFrames * 0.45 + 20], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return (
    <Sheet no="A-201" title="Live 3D model">
      <Heading kicker="04 · 3D" title={<>Every edit,<br />in 3D.</>} w={460} size={72}
        sub="Cut it open to see the rooms, or step outside for the elevation." />
      <Chips x={96} y={650} w={500} items={["Sunshades", "Parapet & coping", "Plinth", "Glass balcony rail", "Compound wall & gate", "Lawn and trees"]} />
      <div style={{ opacity: 1 - swap }}><Window src="shots/12-3d-cutaway.png" x={620} y={140} w={1210} crop={[0, 40, 1570, 1000]} zoom={[0.45, 0.5, 1.1]} /></div>
      <div style={{ opacity: swap }}><Window src="shots/13-3d-outside.png" x={620} y={140} w={1210} crop={[0, 40, 1570, 1000]} delay={0} zoom={[0.5, 0.4, 1.1]} /></div>
    </Sheet>
  );
};

const LOOKS: [string, string][] = [["Modern box", "board-facades-v0"], ["Contemporary Indian", "board-facades-v1"], ["Kerala sloped roof", "board-facades-v2"], ["Chettinad", "board-facades-v3"], ["Minimal", "board-facades-v4"]];

export const Facades: React.FC = () => (
  <Sheet no="A-202" title="Five outside looks">
    <Heading kicker="05 · Facades · Blender" title={<>Five looks, one run<br />of Blender.</>} w={1400} size={60} y={80} />
    {LOOKS.map(([name, img], i) => (
      <Frame key={name} src={`renders/${img}.png`} label={name} delay={14 + i * 8} drift={1.05}
        x={i < 3 ? 96 + i * 585 : 388 + (i - 3) * 585} y={i < 3 ? 300 : 650} w={555} h={330} />
    ))}
  </Sheet>
);

/** A picture that fills the frame and drifts slowly. */
const Full: React.FC<{ src: string; from: number; to: number; pan?: number }> = ({ src, from, to, pan = 0 }) => {
  const f = useCurrentFrame();
  const t = interpolate(f, [from, to], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  return <Img src={staticFile(src)} style={{ position: "absolute", width: "100%", height: "100%", objectFit: "cover", transform: `scale(${1.03 + t * 0.06}) translateX(${pan * (t - 0.5)}px)` }} />;
};

const Plate: React.FC<{ kicker: string; title: string; note?: string }> = ({ kicker, title, note }) => (
  <>
    <div style={{ position: "absolute", inset: 0, background: "linear-gradient(to top, rgba(16,20,19,.78) 0%, rgba(16,20,19,.25) 24%, rgba(16,20,19,0) 42%)" }} />
    <div style={{ position: "absolute", left: 96, bottom: 84, color: "#F7F2E8" }}>
      <div style={{ fontFamily: T.mono, fontSize: 21, letterSpacing: "0.16em", color: "#F0A07A", fontWeight: 600 }}>{kicker.toUpperCase()}</div>
      <div style={{ fontFamily: T.serif, fontSize: 84, lineHeight: 1.05, marginTop: 10 }}>{title}</div>
    </div>
    {note && <div style={{ position: "absolute", right: 96, bottom: 96, fontFamily: T.mono, fontSize: 24, letterSpacing: "0.12em", color: "#F7F2E8", padding: "12px 22px",
      border: "1.5px solid rgba(247,242,232,.55)", borderRadius: 8, background: "rgba(16,20,19,.45)" }}>{note.toUpperCase()}</div>}
  </>
);

/** The same view four times: the bare model, wiped into daylight, then golden hour, then night. */
export const Reveal: React.FC = () => {
  const f = useCurrentFrame();
  const n = useLen();
  const at = (p: number) => Math.round(n * p);
  const c = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
  const wipe = interpolate(f, [at(0.17), at(0.40)], [0, 100], { ...c, easing: ease });
  const gold = interpolate(f, [at(0.55), at(0.63)], [0, 1], c);
  const night = interpolate(f, [at(0.75), at(0.83)], [0, 1], c);
  const k = 1.02 + 0.07 * (f / n);
  const pic = (src: string, style: React.CSSProperties = {}) => (
    <Img src={staticFile(src)} style={{ position: "absolute", width: "100%", height: "100%", objectFit: "cover", ...style }} />
  );
  const note = night > 0.5 ? "Night" : gold > 0.5 ? "Golden hour" : wipe > 50 ? "Day" : "3D model";
  return (
    <AbsoluteFill style={{ background: T.ink, overflow: "hidden" }}>
      <AbsoluteFill style={{ transform: `scale(${k})` }}>
        {pic("renders/front-clay.png")}
        {pic("renders/front-view.png", { clipPath: `inset(0 ${100 - wipe}% 0 0)` })}
        {pic("renders/front-golden.png", { opacity: gold })}
        {pic("renders/front-night.png", { opacity: night })}
        {wipe > 0 && wipe < 100 && <div style={{ position: "absolute", left: `${wipe}%`, top: 0, bottom: 0, width: 5, marginLeft: -2, background: T.terra, boxShadow: "0 0 26px rgba(217,98,50,.9)" }} />}
      </AbsoluteFill>
      <Plate kicker="06 · Realistic renders" title="Your model, made real." note={note} />
    </AbsoluteFill>
  );
};

const ROOMS: [string, string][] = [["living", "Living room"], ["kitchen", "Kitchen"], ["bedroom2", "Bedroom"], ["aerial-cut-away", "Aerial cut-away"], ["master-bedroom", "Master bedroom"]];

/** Every room, full frame, one after another. */
export const Renders: React.FC = () => {
  const f = useCurrentFrame();
  const n = useLen();
  const rooms = n < 220 ? ROOMS.slice(0, 4) : ROOMS; // the short cut has time for four
  const step = n / rooms.length;
  const on = Math.min(rooms.length - 1, Math.floor(f / step));
  return (
    <AbsoluteFill style={{ background: T.ink, overflow: "hidden" }}>
      {rooms.map(([img], i) => (
        <AbsoluteFill key={img} style={{ opacity: i === 0 ? 1 : interpolate(f, [i * step - 5, i * step + 9], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }) }}>
          <Full src={`renders/${img}.png`} from={i * step - 5} to={(i + 1) * step + 10} pan={i % 2 ? -36 : 36} />
        </AbsoluteFill>
      ))}
      <Plate kicker="06 · Rendered on your laptop" title={rooms[on][1]} />
      <div style={{ position: "absolute", right: 96, bottom: 110, display: "flex", gap: 10 }}>
        {rooms.map(([r], i) => <div key={r} style={{ width: i === on ? 54 : 22, height: 6, borderRadius: 3, background: i === on ? T.terra : "rgba(247,242,232,.5)" }} />)}
      </div>
    </AbsoluteFill>
  );
};

export const Walk: React.FC = () => (
  <Sheet no="A-204" title="Walkthrough" dark>
    <Heading kicker="06 · Walkthrough" title={<>Walk in.<br />Record the tour.</>} w={520} size={64} dark
      sub="A video that visits every room, on every floor." />
    <div style={{ position: "absolute", left: 640, top: 150, width: 1190, height: 670, borderRadius: 12, overflow: "hidden", opacity: useIn(6, 20),
      boxShadow: "0 30px 80px rgba(0,0,0,.5)", border: "6px solid #2A322F" }}>
      <OffthreadVideo src={staticFile("renders/walkthrough.mp4")} muted startFrom={26} style={{ width: "100%", height: "100%", objectFit: "cover" }} />
    </div>
  </Sheet>
);

export const Drawings: React.FC = () => {
  const f = useCurrentFrame();
  return (
    <Sheet no="A-301" title="Drawing set">
      <Heading kicker="07 · Drawings" title={<>The drawing set<br />writes itself.</>} w={560} size={62}
        sub="Plans with dimensions, elevations, a section through the stair, schedules. A3, with your title block." />
      {[["sheets/sheet1.png", -6, 760, 200], ["sheets/sheet2.png", 2, 1000, 150], ["sheets/sheet3.png", 7, 1220, 240]].map(([src, rot, x, y], i) => {
        const a = interpolate(f - 10 - i * 12, [0, 20], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: ease });
        return (
          <div key={String(src)} style={{ position: "absolute", left: Number(x), top: Number(y) + (1 - a) * 60, width: 620, opacity: a,
            transform: `rotate(${Number(rot) * a}deg)`, boxShadow: "0 24px 50px rgba(60,45,25,.25)", background: "#fff" }}>
            <Img src={staticFile(String(src))} style={{ width: "100%", display: "block" }} />
          </div>
        );
      })}
    </Sheet>
  );
};

export const Estimate: React.FC = () => (
  <Sheet no="A-401" title="Estimate">
    <Heading kicker="08 · Estimate (BOQ)" title={<>Measured from<br />the model.</>} w={560} size={62}
      sub="Brickwork, concrete, plaster, flooring, steel and more. Your rates. Excel with live formulas." />
    <Stat value={stats.total} prefix="₹ " label="estimated cost" x={96} y={640} delay={30} color={T.terra} />
    <Stat value={stats.per_m2} prefix="₹ " label="per m² built-up" x={96} y={820} delay={44} />
    <Window src="shots/17-estimate.png" x={720} y={150} w={1110} crop={[0, 40, 1560, 1000]} zoom={[0.3, 0.2, 1.08]} />
  </Sheet>
);

export const Checks: React.FC = () => (
  <Sheet no="A-402" title="Checks">
    <Heading kicker="09 · Checks" title={<>Checked while<br />you design.</>} w={560} size={62} />
    <Points x={96} y={400} w={560} items={[
      ["Plot rules", "setbacks, coverage, FSI, height"],
      ["NBC 2016 rooms", "areas, widths, heights, ventilation"],
      ["Stairs", "risers, treads and flight width"],
      ["Vastu (optional)", "every room scored by direction"],
    ]} />
    <Window src="shots/18-checks.png" x={720} y={150} w={1110} crop={[0, 40, 1560, 1000]} zoom={[0.3, 0.3, 1.06]} />
    <Stat value={stats.pass} label="rules pass" x={96} y={860} delay={50} color={T.sage} />
    <Stat value={stats.vastu} suffix="/100" label="vastu score" x={380} y={860} delay={60} />
  </Sheet>
);

export const Bim: React.FC = () => (
  <Sheet no="A-501" title="Open BIM">
    <Heading kicker="10 · Open BIM" title={<>Speaks IFC.<br />Opens anywhere.</>} w={700} size={66}
      sub="Walls, rooms, stairs, roof and railings with the standard property sets and quantities." />
    <Chips x={96} y={600} w={720} tone="ink" items={["IfcWall", "IfcSpace", "IfcStair · half turn", "IfcRoof", "IfcRailing", "Pset_WallCommon", "Qto quantities"]} />
    <Chips x={96} y={790} w={720} tone="terra" delay={50} items={["FreeCAD", "Blender + Bonsai", "Revit", "AutoCAD · DXF / DWG"]} />
    <Window src="shots/23-export.png" x={1100} y={140} w={620} crop={[1240, 0, 680, 760]} delay={10} />
  </Sheet>
);

export const Local: React.FC = () => (
  <Sheet no="A-601" title="Mac and Windows" dark>
    <Heading kicker="11 · Private by design" title={<>Runs offline,<br />on Mac and Windows.</>} w={1400} size={86} y={200} dark
      sub="An ordinary 8 GB laptop is enough. No upload, no server, no waiting: plans, AI, 3D, renders and drawings, all on your computer." />
    <div style={{ position: "absolute", left: 96, top: 700, display: "flex", gap: 22 }}>
      {[["macOS", "Apple silicon"], ["Windows", "10 and 11"], ["Blender", "renders in the background"], ["Ollama", "local AI model"]].map(([a, b], i) => {
        const t = useIn(30 + i * 8, 18);
        return (
          <div key={a} style={{ opacity: t, transform: `translateY(${(1 - t) * 20}px)`, border: "1.5px solid rgba(243,238,228,.3)", borderRadius: 12, padding: "20px 26px", minWidth: 300 }}>
            <div style={{ fontSize: 30, fontWeight: 600, color: "#F7F2E8" }}>{a}</div>
            <div style={{ fontFamily: T.mono, fontSize: 17, color: "rgba(247,242,232,.6)", marginTop: 8, letterSpacing: "0.06em" }}>{b.toUpperCase()}</div>
          </div>
        );
      })}
    </div>
  </Sheet>
);

export const Outro: React.FC = () => {
  const a = useIn(6, 30);
  return (
    <Sheet no="A-999" title="CivilPlan">
      <Frame src="renders/front-golden.png" x={1030} y={250} w={790} h={444} delay={8} label="your next project" drift={1.06} />
      <AbsoluteFill style={{ alignItems: "flex-start", justifyContent: "center", paddingLeft: 120 }}>
        <div style={{ opacity: a, transform: `translateY(${(1 - a) * 20}px)` }}>
          <div style={{ display: "flex", alignItems: "center", gap: 22 }}>
            <div style={{ width: 84, height: 84, borderRadius: 20, background: T.ink, display: "grid", placeItems: "center" }}>
              <svg width="48" height="48" viewBox="0 0 20 20" fill="none" stroke={T.terra} strokeWidth="2"><path d="M3 17V8l7-5 7 5v9H3zM3 12h14M10 12v5" /></svg>
            </div>
            <div style={{ fontFamily: T.serif, fontSize: 104 }}>CivilPlan</div>
          </div>
          <div style={{ fontFamily: T.serif, fontSize: 52, color: T.ink2, marginTop: 24 }}>From drawing to walkable house.</div>
          <div style={{ fontFamily: T.mono, fontSize: 20, letterSpacing: "0.14em", color: T.terra, marginTop: 40 }}>
            IMPORT · DESIGN · CHECK · ESTIMATE · RENDER · HAND OVER
          </div>
        </div>
      </AbsoluteFill>
    </Sheet>
  );
};
