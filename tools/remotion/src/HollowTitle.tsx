import React from 'react';
import {AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';

// 鏤空字開場：黑幕上挖出字形，影片從字裡透出來；字放大衝出畫面、黑幕淡掉，觀眾像穿過字進入影片。
// 用透明度挖洞，疊在影片上等於剪映的「黑底白字＋正片疊底」，export 不用另外做混合模式。
export const HollowTitle: React.FC<{text: string}> = ({text}) => {
  const f = useCurrentFrame();
  const {width: W, height: H, durationInFrames: D} = useVideoConfig();
  const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;
  const enter = interpolate(f, [0, D * 0.15], [0, 1], {...clamp, easing: Easing.out(Easing.cubic)});
  const push = interpolate(f, [D * 0.15, D * 0.55], [1, 1.08], clamp);
  const fly = interpolate(f, [D * 0.55, D], [0, 1], {...clamp, easing: Easing.in(Easing.cubic)});
  const scale = (0.85 + 0.15 * enter) * push * (1 + fly * 24);
  const veil = interpolate(f, [D * 0.8, D], [1, 0], clamp);  // 字縫也會被放大，最後把黑幕淡掉保證整個畫面打開
  const size = Math.min((W * 0.82) / [...text].length, H * 0.3);
  const [cx, cy] = [W / 2, H / 2];
  return (
    <AbsoluteFill style={{opacity: veil}}>
      <svg width={W} height={H}>
        <defs>
          <mask id="hole">
            <rect width={W} height={H} fill="white" />
            <text x={cx} y={cy} fill="black" stroke="black" strokeWidth={size * 0.05} strokeLinejoin="round" textAnchor="middle" dominantBaseline="central" opacity={enter}
              fontFamily='"Microsoft JhengHei", sans-serif' fontWeight={900} fontSize={size}
              transform={`translate(${cx} ${cy}) scale(${scale}) translate(${-cx} ${-cy})`}>{text}</text>
          </mask>
        </defs>
        <rect width={W} height={H} fill="black" mask="url(#hole)" />
      </svg>
    </AbsoluteFill>
  );
};
