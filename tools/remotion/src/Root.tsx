import React from 'react';
import {Composition, staticFile} from 'remotion';
import {IntroCard} from './IntroCard';
import {QuoteLine} from './QuoteLine';
import {HollowTitle} from './HollowTitle';

// studio.py 傳進來的共同參數：成片類型決定尺寸，duration 秒數決定長度
type Base = {type?: 'S' | 'L'; duration?: number};
const meta = ({props}: {props: Base}) => {
  const [width, height] = props.type === 'L' ? [1920, 1080] : [1080, 1920];
  return {width, height, fps: 30, durationInFrames: Math.round((props.duration ?? 3) * 30)};
};

// library/fonts 是 public 資料夾（--public-dir），字型不用安裝
const css = `@font-face{font-family:"SHS Light";src:url("${staticFile('SourceHanSansTW-Light.otf')}")}`;
export const fontStyle = <style>{css}</style>;

export const Root: React.FC = () => (
  <>
    <Composition id="IntroCard" component={IntroCard} width={1080} height={1920} fps={30} durationInFrames={90}
      defaultProps={{type: 'S', duration: 3, name: '阿凱', role: '球隊隊長', note: '這一年打了 48 場'}}
      calculateMetadata={meta} />
    <Composition id="QuoteLine" component={QuoteLine} width={1080} height={1920} fps={30} durationInFrames={90}
      defaultProps={{type: 'S', duration: 3.5, text: '有些夜晚，值得記一輩子'}}
      calculateMetadata={meta} />
    <Composition id="HollowTitle" component={HollowTitle} width={1080} height={1920} fps={30} durationInFrames={90}
      defaultProps={{type: 'S', duration: 3, text: '大海'}}
      calculateMetadata={meta} />
  </>
);
