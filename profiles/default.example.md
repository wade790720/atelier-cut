# Creator Taste Profile (Example Template)

> Copy this file to `profiles/<your_name>.local.md` (gitignored) and customize your personal aesthetic, pacing, typography, and anti-patterns.
> Before editing any project, the AI reads your active profile + `references/剪輯守則.md` + `references/` notes, absorbing techniques contextually without over-showing-off.

## 1. Aesthetic North Star（美學核心）
- **Core vibe**: Clean, restrained, timeless, high-clarity visual order
- **Formula**: Visual Order + Precision Motion + Tactile Detail + Restrained Information + Breathing Room + Subtle Sound Design
- **Hard Anti-Patterns（絕對不要）**:
  - No tacky gold gradients / fake luxury ornaments
  - No heavy vignette or artificial noise unless explicitly requested
  - No template-style full-screen transitions on every cut

## 2. Color & Image Baseline（調色基調）
- **Color space**: Strict `BT.709 / tv` end-to-end (no `BT.601` teal/haze drift)
- **Grading strategy**: Scene-aware per-shot grading (`sky_ocean`, `indoor_warm`, `night_neon`, `daylight_travel`) rather than one flat global LUT
- **Reference frames**: Drop favorite color-reference stills in `profiles/refs/` (gitignored)

## 3. Typography & Motion（字體與動態）
- **Primary font pairing**: Clean ultra-light sans-serif (`SF-Pro-Text-Light` / `LINESeedTW_OTF_Th`) + Traditional Chinese `SourceHanSansTW-Light`
- **Motion style**: Subtle 30fps cubic ease-out float & delicate tracking breath (never bouncy or flashy)
- **Information density**: Keep captions minimal (`YYYY.MM | Location · Event`), leave generous negative space

## 4. Sound Design（聲音與配樂）
- **Music**: Narrative-driven pacing, seamless crossfades (`qsin`), natural endings
- **Diegetic Foley & J-Cuts**: Spatial-EQ ambient beds (`hp/lp + subtle reverb`) entering 1–2.8s before major scene/chapter shifts
- **Master loudness**: `-15.0 LUFS` target, True Peak `<= -1.0 dBFS`

## 5. Reference & Learning Workflow（吸收參考資料原則）
- Drop Xiaohongshu / YouTube / Bilibili videos into `references/editing/` or `references/storytelling/`
- Run `python tools/studio.py learn <video>` to generate keyframe sheets & pacing metrics
- Distill **why** a technique works (not blind copying), apply only where the story calls for it
