import React from 'react';
import {AbsoluteFill, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';
import {fontStyle} from './Root';

// 角色出場卡：左下角，細線先長出來，名字從左滑入，最後整張往左收掉
export const IntroCard: React.FC<{name: string; role?: string; note?: string}> = ({name, role, note}) => {
  const f = useCurrentFrame();
  const {fps, width, durationInFrames} = useVideoConfig();
  const u = width / 1080;
  const enter = spring({frame: f, fps, config: {damping: 200}, durationInFrames: 18});
  const leave = interpolate(f, [durationInFrames - 12, durationInFrames], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  const line = interpolate(f, [0, 14], [0, 1], {extrapolateRight: 'clamp'});
  const x = (1 - enter) * -60 * u - leave * 80 * u;
  const op = enter * (1 - leave);
  return (
    <AbsoluteFill>
      {fontStyle}
      <div style={{position: 'absolute', left: 72 * u, bottom: 520 * u, transform: `translateX(${x}px)`, opacity: op,
        color: 'white', textShadow: '0 2px 18px rgba(0,0,0,.55)'}}>
        <div style={{width: 120 * u * line, height: 3 * u, background: '#e8c27a', marginBottom: 22 * u}} />
        <div style={{fontFamily: 'Microsoft JhengHei', fontWeight: 700, fontSize: 92 * u, letterSpacing: 8 * u, lineHeight: 1.1}}>{name}</div>
        {role && <div style={{fontFamily: 'SHS Light', fontSize: 40 * u, letterSpacing: 10 * u, marginTop: 14 * u, opacity: .9}}>{role}</div>}
        {note && <div style={{fontFamily: 'SHS Light', fontSize: 30 * u, letterSpacing: 4 * u, marginTop: 18 * u, opacity: .7}}>{note}</div>}
      </div>
    </AbsoluteFill>
  );
};
