// Copyright (c) 2026 Gokulakrishnan. All rights reserved. Proprietary and confidential.
// No copying, reverse engineering, AI training or AI reproduction. See LICENSE and AI_POLICY.md.
import { Composition } from "remotion";
import { CivilPlanReel, REEL_FRAMES } from "./Reel";
import { CUTS, CivilPlanLinkedIn, CivilPlanMusic, CivilPlanVoice, FPS, totalFrames } from "./Video";

export const RemotionRoot: React.FC = () => (
  <>
    {/* 16:9 product video: website, YouTube, LinkedIn video posts. */}
    <Composition id="CivilPlanVoice" component={CivilPlanVoice} durationInFrames={totalFrames(CUTS.voice)} fps={FPS} width={1920} height={1080} />
    <Composition id="CivilPlanMusic" component={CivilPlanMusic} durationInFrames={totalFrames(CUTS.music)} fps={FPS} width={1920} height={1080} />
    {/* 9:16 Instagram reel: real footage only, cut on the beat. */}
    <Composition id="CivilPlanReel" component={CivilPlanReel} durationInFrames={REEL_FRAMES} fps={30} width={1080} height={1920} />
    {/* 4:5 one-minute cut for the LinkedIn feed, with captions for muted viewing. */}
    <Composition id="CivilPlanLinkedIn" component={CivilPlanLinkedIn} durationInFrames={totalFrames(CUTS.linkedin)} fps={FPS} width={1080} height={1350} />
  </>
);
