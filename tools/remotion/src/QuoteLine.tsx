import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import {fontStyle} from './Root';

// 金句過場：字一個一個從模糊變清楚，停一下再整句淡出
export const QuoteLine: React.FC<{text: string}> = ({text}) => {
  const f = useCurrentFrame();
  const {width, durationInFrames} = useVideoConfig();
  const u = width / 1080;
  const out = interpolate(f, [durationInFrames - 15, durationInFrames], [1, 0], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
  const per = Math.min(4, (durationInFrames * 0.5) / text.length);  // 字多就加快，留一半時間給觀眾讀
  return (
    <AbsoluteFill style={{justifyContent: 'center', alignItems: 'center', opacity: out}}>
      {fontStyle}
      <div style={{fontFamily: 'SHS Light', color: 'white', fontSize: 64 * u, letterSpacing: 14 * u,
        textShadow: '0 2px 24px rgba(0,0,0,.6)', maxWidth: 900 * u, textAlign: 'center', lineHeight: 1.6}}>
        {[...text].map((ch, i) => {
          const p = interpolate(f, [i * per, i * per + 10], [0, 1], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'});
          return <span key={i} style={{opacity: p, filter: `blur(${(1 - p) * 8 * u}px)`, display: 'inline-block'}}>{ch}</span>;
        })}
      </div>
    </AbsoluteFill>
  );
};
