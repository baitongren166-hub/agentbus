/* 液态折射波：从头像那边鼓起一道彩色光波，扫过条形，字被折弯、化开再落定，颜色留在玻璃边上慢慢散掉。
   平时不画，一道波走完就把画布撤掉。

   光波的时间线和着色器改自 Distortion waves（Jakub Antalik，https://github.com/Jakubantalik/Libraries.dev）：
   画面改成带透明度的，好叠在系统画的玻璃上；内容直接从页面上的字和图画出来。

   MIT License — Copyright (c) 2026 Jakub Antalik
   Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
   documentation files (the "Software"), to deal in the Software without restriction, including without limitation
   the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and
   to permit persons to whom the Software is furnished to do so, subject to the following conditions:
   The above copyright notice and this permission notice shall be included in all copies or substantial portions of
   the Software.
   THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO
   THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
   AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF
   CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS
   IN THE SOFTWARE. */
(function (g) {
  "use strict";
  const VERT = `#version 300 es
in vec2 aPos;
out vec2 vUv;
void main() { vUv = aPos * 0.5 + 0.5; gl_Position = vec4(aPos, 0.0, 1.0); }`;
  const COPY = `#version 300 es
precision highp float;
in vec2 vUv;
uniform sampler2D uTex;
uniform float uLod;
out vec4 outColor;
void main() { outColor = textureLod(uTex, vUv, uLod); }`;
  const BLUR = `#version 300 es
precision highp float;
in vec2 vUv;
uniform sampler2D uTex;
uniform vec2 uStep;
uniform float uSigma;
out vec4 outColor;
void main() {
  float r = ceil(uSigma * 3.0);
  vec4 acc = vec4(0.0);
  float wsum = 0.0;
  for (float i = -48.0; i <= 48.0; i += 1.0) {
    if (abs(i) > r) continue;
    float w = exp(-0.5 * i * i / (uSigma * uSigma));
    acc += texture(uTex, vUv + uStep * i) * w;
    wsum += w;
  }
  outColor = acc / wsum;
}`;
  const MAIN = `#version 300 es
precision highp float;
uniform vec2 uSize;
uniform vec2 uPx;
uniform float uBase;
uniform vec2 uSizeC;
uniform vec2 uSizeR;
uniform float uF[19];
uniform sampler2D uC0;
uniform sampler2D uC1;
uniform sampler2D uC2;
uniform sampler2D uR0;
uniform sampler2D uR1;
uniform sampler2D uR2;
uniform int uContent;
uniform int uLens;
uniform int uRound;
uniform float uFloor;
uniform float uAmplitude;
uniform float uLensWidth;
uniform float uAberration;
uniform float uBlur;
uniform float uBlurAhead;
uniform float uBlurBehind;
uniform float uNear;
uniform vec3 uPal[9];
uniform int uPalCount;
uniform vec3 uAhead;
uniform vec3 uBehind;
uniform float uLead;
uniform float uTail;
uniform float uStrength;
uniform float uRimWidth;
uniform float uRimSoftness;
uniform float uCorner;
uniform float uUneven;
uniform float uPulse;
uniform float uHairW;
uniform float uHairO;
uniform float uHairWhite;
uniform float uLight;
uniform vec3 uLumps[7];
out vec4 outColor;
const float coverZone = 60.0;
const float PI = 3.14159265;
struct Field { float d; vec2 n; vec2 q; vec2 raw; float g; };
float heldAt(vec2 p) {
  if (uF[16] <= 0.0) return 1.0;
  return smoothstep(uF[16] * 0.9, uF[16] * 1.8, length(p - vec2(uF[0], uF[1])));
}
Field fieldAt(vec2 p) {
  vec2 raw = p - vec2(uF[0], uF[1]);
  float cs = cos(uF[14]), sn = sin(uF[14]);
  vec2 q = vec2(cs * raw.x + sn * raw.y, -sn * raw.x + cs * raw.y);
  float spine = uF[2], radius = uF[3], squash = uF[4], time = uF[5], swell = uF[7];
  float mx = q.x * squash;
  vec2 v = vec2(max(abs(mx) - spine, 0.0), q.y);
  float l = max(length(v), 1e-3);
  vec2 grad = vec2(v.x * sign(q.x) * squash, v.y) / l;
  float g = max(length(grad), 1e-3);
  float bend;
  if (uF[15] > 0.5) {
    float a = atan(q.y, q.x);
    bend = 0.62 * sin(2.0 * a + time * 1.1) + 0.38 * sin(3.0 * a - time * 1.5 + 1.7);
  } else {
    float s = mx * 0.0058;
    bend = 0.62 * sin(s + time * 1.1) + 0.38 * sin(s * 2.1 - time * 1.5 + 1.7);
  }
  vec2 n = grad / g;
  Field o;
  o.d = (l - radius) / g + swell * bend;
  o.n = vec2(cs * n.x - sn * n.y, sn * n.x + cs * n.y);
  o.q = q;
  o.raw = raw;
  o.g = g;
  return o;
}
vec4 side(sampler2D a, sampler2D b, sampler2D c, vec2 size, vec2 s, float tn, float tf) {
  vec2 uv = s / size;
  vec4 col = textureLod(a, uv, 0.0);
  if (tn > 0.0) col = mix(col, textureLod(b, uv, 0.0), tn);
  if (tf > 0.0) col = mix(col, textureLod(c, uv, 0.0), tf);
  return col;
}
const vec3 spectrum[5] = vec3[5](
  vec3(0.571, 0.0, 0.0), vec3(0.343, 0.206, 0.0), vec3(0.086, 0.588, 0.086), vec3(0.0, 0.206, 0.343), vec3(0.0, 0.0, 0.571)
);
vec4 lensed(int which, vec2 s, vec2 split, float tn, float tf) {
  if (dot(split, split) < 0.0625) {
    return which == 0 ? side(uC0, uC1, uC2, uSizeC, s, tn, tf) : side(uR0, uR1, uR2, uSizeR, s, tn, tf);
  }
  vec4 o = vec4(0.0);
  for (int i = 0; i < 5; i++) {
    float along = float(i) / 4.0 * 2.0 - 1.0;
    vec4 c = which == 0 ? side(uC0, uC1, uC2, uSizeC, s + split * along, tn, tf) : side(uR0, uR1, uR2, uSizeR, s + split * along, tn, tf);
    o += c * vec4(spectrum[i], 0.2);
  }
  o.a = clamp(max(o.a, max(o.r, max(o.g, o.b))), 0.0, 1.0);
  return o;
}
float continuousRectSDF(vec2 p, vec2 halfSize, float radius) {
  float a = min(radius * 1.528665, min(halfSize.x, halfSize.y));
  vec2 q = abs(p) - (halfSize - a);
  if (q.x <= 0.0 || q.y <= 0.0) return max(abs(p.x) - halfSize.x, abs(p.y) - halfSize.y);
  const float n = 3.26;
  vec2 u = q / a;
  float norm = pow(pow(u.x, n) + pow(u.y, n), 1.0 / n);
  vec2 gg = pow(u / max(norm, 1e-4), vec2(n - 1.0));
  return (norm - 1.0) * a / max(length(gg), 1e-3);
}
float edgeSDF(vec2 p, vec2 halfSize, float radius) {
  if (uRound == 0) return continuousRectSDF(p, halfSize, radius);
  float r = min(radius, min(halfSize.x, halfSize.y));
  vec2 q = abs(p) - (halfSize - r);
  return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}
vec2 perimeterAt(vec2 p, vec2 halfSize, float r) {
  float ex = max(halfSize.x - r, 0.0);
  float ey = max(halfSize.y - r, 0.0);
  float arc = 0.5 * PI * r;
  float P = 4.0 * (ex + ey + arc);
  float ax = abs(p.x), ay = abs(p.y);
  if (ax > ex && ay > ey) {
    vec2 v = p - vec2(sign(p.x) * ex, sign(p.y) * ey);
    float a, base;
    if (p.x >= 0.0 && p.y < 0.0) { a = atan(v.x, -v.y); base = ex; }
    else if (p.x >= 0.0) { a = atan(v.y, v.x); base = ex + arc + 2.0 * ey; }
    else if (p.y >= 0.0) { a = atan(-v.x, v.y); base = 3.0 * ex + 2.0 * arc + 2.0 * ey; }
    else { a = atan(-v.y, -v.x); base = 3.0 * ex + 3.0 * arc + 4.0 * ey; }
    return vec2(base + r * clamp(a, 0.0, 0.5 * PI), P);
  }
  bool sideHit = ax > ex ? true : (ay > ey ? false : (halfSize.x - ax) < (halfSize.y - ay));
  if (sideHit) return vec2(p.x >= 0.0 ? ex + arc + (p.y + ey) : 3.0 * ex + 3.0 * arc + 2.0 * ey + (ey - p.y), P);
  return vec2(p.y < 0.0 ? (p.x >= 0.0 ? p.x : P + p.x) : ex + 2.0 * arc + 2.0 * ey + (ex - p.x), P);
}
float rimThickness(float s, float P) {
  float t = 0.08;
  for (int i = 0; i < 7; i++) {
    float ds = s - uLumps[i].x;
    ds -= P * floor(ds / P + 0.5);
    float k = ds / uLumps[i].y;
    t += uLumps[i].z * exp(-k * k);
  }
  return t / 1.0498;
}
float dither(vec2 p) { return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715)))) - 0.5; }
vec3 paletteAt(float u) {
  float x = fract(u) * float(uPalCount);
  int i = min(int(x), uPalCount - 1);
  int j = i + 1 == uPalCount ? 0 : i + 1;
  float m = fract(x);
  m = m * m * (3.0 - 2.0 * m);
  return mix(uPal[i], uPal[j], m);
}
vec3 oklabToSRGB(vec3 c) {
  float l = c.x + 0.3963377774 * c.y + 0.2158037573 * c.z;
  float m = c.x - 0.1055613458 * c.y - 0.0638541728 * c.z;
  float s = c.x - 0.0894841775 * c.y - 1.2914855480 * c.z;
  l = l * l * l; m = m * m * m; s = s * s * s;
  vec3 lin = clamp(vec3(
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s
  ), 0.0, 1.0);
  return mix(12.92 * lin, 1.055 * pow(lin, vec3(1.0 / 2.4)) - 0.055, step(vec3(0.0031308), lin));
}
void paint() {
  vec2 p = vec2(gl_FragCoord.x, uPx.y - gl_FragCoord.y + uBase) * (uSize.x / uPx.x);
  Field w = fieldAt(p);
  float energy = uF[6], gravity = uF[10];
  float held = heldAt(p);
  vec2 s = p;
  vec2 split = vec2(0.0);
  if (uLens == 1) {
    float u = w.d / (uLensWidth * (w.d > 0.0 ? 0.85 : 1.5));
    float lift = exp(-u * u);
    float r = max(length(w.raw), 1.0);
    vec2 swollen = w.n * energy * uAmplitude * lift * held;
    vec2 inward = w.raw / r;
    s = p - swollen + inward * gravity * exp(-r / 900.0) * held;
    split = (swollen - inward * gravity * exp(-r / 240.0) * held) * uAberration;
  }
  float bu = w.d / (w.d > 0.0 ? uBlurAhead : uBlurBehind);
  float radius = energy * uBlur * exp(-bu * bu) * held;
  float tn = clamp(radius / max(uNear, 1e-3), 0.0, 1.0);
  tn = tn * tn * (3.0 - 2.0 * tn);
  float tf = clamp((radius - uNear) / max(uBlur - uNear, 1e-3), 0.0, 1.0);
  tf = tf * tf * (3.0 - 2.0 * tf);
  float cover = 1.0;
  if (uContent == 1 && uF[17] > 0.5) cover = smoothstep(-coverZone, coverZone, w.d);
  if (uContent == 0) cover = 0.0;
  vec4 pic = vec4(0.0);
  if (uFloor > 0.0) {
    if (cover < 1.0) pic = lensed(1, s, split, tn, tf);
    if (cover > 0.0) pic = mix(pic, lensed(0, s, split, tn, tf), cover);
  }
  float d = w.d, time = uF[5], glow = uF[11], rim = uF[13];
  vec2 c = p - uSize * 0.5;
  float inset = max(-edgeSDF(c, uSize * 0.5, uCorner), 0.0);
  bool nearEdge = rim > 0.0 && inset < max(uRimWidth * 2.2 * (1.0 + 1.9 * uUneven), uHairW * 0.5 + 0.75);
  if (glow <= 0.0 && !nearEdge) {
    outColor = pic;
    return;
  }
  bool ring = uF[15] > 0.5;
  float turn = atan(w.q.y, w.q.x);
  float along = w.q.x * 0.0068;
  float lobes = ring
    ? 0.5 + 0.5 * sin(2.0 * turn + time * 1.4) * cos(turn - time * 0.7 + 1.2)
    : 0.5 + 0.5 * sin(along * 1.3 + time * 1.4) * cos(along * 0.6 - time * 0.7 + 1.2);
  float bandA = 0.0;
  if (glow > 0.0 && d < uLead) {
    if (d >= 0.0) {
      float k = 1.0 - d / uLead;
      bandA = k * k * k * (k * (k * 6.0 - 15.0) + 10.0);
    } else {
      bandA = pow(1.0 - clamp(-d / (uTail * mix(0.6, 1.3, lobes)), 0.0, 1.0), 2.3);
    }
    bandA *= glow * uStrength * mix(0.6, 1.0, exp(-inset / 140.0)) * held;
  }
  float aroundA = atan(c.y / uSize.y, c.x / uSize.x);
  float rimA = 0.0;
  float hairA = 0.0;
  float shimmer = 0.5;
  if (nearEdge) {
    vec2 edge = perimeterAt(c, uSize * 0.5, uCorner);
    float thickness = 1.0;
    if (uUneven > 0.0) thickness = max(1.0 + (rimThickness(edge.x, edge.y) - 1.0) * uUneven, 0.04);
    float hk = inset / (uRimWidth * thickness);
    float hug = exp(-hk * hk);
    float reached = 1.0 - smoothstep(-uLead * 0.7, uLead * 0.5, d);
    float kept = smoothstep(-uRimSoftness, uRimSoftness, d + (uF[3] - uF[12]) / w.g);
    shimmer = 0.5 + 0.5 * sin(time * 3.4 - edge.x / edge.y * 4.0 * PI);
    rimA = hug * reached * kept * rim * mix(1.0, 0.7 + 0.3 * shimmer, uPulse);
    if (uHairW > 0.0) {
      float line = 1.0 - smoothstep(uHairW * 0.5, uHairW * 0.5 + 0.75, inset);
      float hairKept = smoothstep(-uRimSoftness, uRimSoftness, d + (uF[3] - uF[18]) / w.g);
      hairA = line * reached * hairKept * rim * uHairO
        * mix(0.5, 1.0, smoothstep(0.1, 1.5, thickness))
        * mix(1.0, 0.55 + 0.45 * shimmer, uPulse);
    }
  }
  float a = 1.0 - (1.0 - bandA) * (1.0 - rimA);
  float total = 1.0 - (1.0 - a) * (1.0 - hairA);
  if (total <= 0.0005) {
    outColor = pic;
    return;
  }
  float flow = 0.62 + (ring ? turn / (2.0 * PI) : along * 0.2) + time * 0.13 + d * 0.0015 + (ring ? 0.0 : 0.05 * sin(w.q.y * 0.009 + time));
  vec3 lab = paletteAt(flow);
  lab = mix(lab, uAhead, 0.5 * exp(-pow((d - 30.0) / 50.0, 2.0)));
  lab = mix(lab, uBehind, 0.5 * exp(-pow((d + 84.0) / 72.0, 2.0)));
  lab.yz *= 1.5;
  lab = mix(lab, vec3(0.99, 0.0, 0.0), 0.6 * (1.0 - uLight) * exp(-pow((d + 8.0) / 26.0, 2.0)));
  vec3 rimLab = paletteAt(aroundA / (2.0 * PI) + time * (0.12 + 0.25 * uPulse) + inset * 0.0012);
  rimLab.yz *= 1.4;
  lab = mix(lab, rimLab, rimA / (rimA + bandA + 1e-4));
  vec3 rgb = oklabToSRGB(lab);
  if (hairA > 0.0) {
    vec3 hair = mix(oklabToSRGB(rimLab), mix(vec3(1.0), vec3(0.05), uLight), uHairWhite * (0.5 + 0.5 * shimmer));
    rgb = (rgb * a * (1.0 - hairA) + hair * hairA) / total;
  }
  float noise = dither(gl_FragCoord.xy) * 2.0 / 255.0;
  float over = clamp(total + noise, 0.0, 1.0);
  outColor = pic * (1.0 - over) + vec4(clamp(rgb + noise, 0.0, 1.0), 1.0) * over;
}
void main() {
  paint();
  vec2 p = vec2(gl_FragCoord.x, uPx.y - gl_FragCoord.y + uBase) * (uSize.x / uPx.x);
  float px = uSize.x / uPx.x;
  outColor *= 1.0 - smoothstep(-0.5 * px, 0.5 * px, edgeSDF(p - uSize * 0.5, uSize * 0.5, uCorner));
}`;

  const SCALE = .42, NEAR = 7, COVER = 60; // SCALE：原版按手机整屏配的尺寸，缩到 34px 高的条形上；块越短再缩一点
  const STYLE = {
    anticipation: .24, travel: 1.9, linger: -.05, rimFade: 2.4, hairLinger: .35, hairFade: 2.3,
    pull: 11, inhale: 56, gather: .33, amplitude: 34, lensWidth: 150, aberration: .78, swell: 22,
    blur: 18, blurAhead: 90, blurBehind: 200, lead: 130, tail: 300, strength: .96,
    rimWidth: 10, uneven: .72, rim: .95, soft: 300, pulse: .6, hairW: 2.4, hairO: .9, hairWhite: .8, lean: .32,
  };
  const PALETTES = {
    colorful: [[[255, 201, 21], [126, 196, 255], [180, 40, 230], [235, 100, 160], [255, 176, 122], [154, 160, 255], [127, 217, 238]], [255, 122, 182], [90, 190, 255]],
    green: [[[53, 186, 0], [140, 235, 90], [0, 196, 110], [190, 250, 130], [40, 160, 60], [110, 225, 160], [90, 210, 40]], [196, 255, 120], [0, 150, 70]],
    red: [[[255, 140, 60], [255, 90, 120], [255, 200, 80], [240, 70, 90], [255, 170, 120], [220, 90, 200], [255, 120, 80]], [255, 220, 120], [200, 60, 160]],
  };

  const clamp = (x, a, b) => Math.min(Math.max(x, a), b);
  const smooth = (a, b, x) => { const t = clamp((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t); };
  function bezier(x1, y1, x2, y2) {
    const b = (s, a, c) => { const r = 1 - s; return 3 * r * r * s * a + 3 * r * s * s * c + s * s * s; };
    return x => {
      if (x <= 0) return 0; if (x >= 1) return 1;
      let lo = 0, hi = 1;
      for (let i = 0; i < 20; i++) { const s = (lo + hi) / 2; if (b(s, x1, x2) < x) lo = s; else hi = s; }
      return b((lo + hi) / 2, y1, y2);
    };
  }
  const TRAVEL = bezier(.22, 1, .36, 1), CLEAR = bezier(.42, 0, .58, 1);
  function oklab(c) {
    const [r, g, b] = c.map(v => (v /= 255) <= .04045 ? v / 12.92 : Math.pow((v + .055) / 1.055, 2.4));
    const l = Math.cbrt(.4122214708 * r + .5363325363 * g + .0514459929 * b), m = Math.cbrt(.2119034982 * r + .6806995451 * g + .1073969566 * b), s = Math.cbrt(.0883024619 * r + .2817188376 * g + .6299787005 * b);
    return [.2104542553 * l + .793617785 * m - .0040720468 * s, 1.9779984951 * l - 2.428592205 * m + .4505937099 * s, .0259040371 * l + .7827717662 * m - .808675766 * s];
  }

  /* 光波走到哪了：全部由时间算出来，和原版逐条对应 */
  const TOTAL = s => s.anticipation + Math.max(s.travel * .6, s.linger + s.rimFade, s.linger + s.hairLinger + s.hairFade);
  function front(t, src, w, h, s, side, f) {
    const total = TOTAL(s), since = t - s.anticipation, gathered = smooth(0, s.anticipation, t), x = clamp(since / s.travel, 0, 1), moved = TRAVEL(x);
    const midX = src.x + src.w / 2, midY = src.y + src.h / 2, r0 = Math.min(src.w, src.h) / 2, length = side ? src.h : src.w, turned = side ? Math.PI / 2 - s.lean : 0;
    const cs = Math.cos(turned), sn = Math.sin(turned);
    let reach = 0;
    for (let i = 0; i < 4; i++) { const dx = (i & 1 ? w : 0) - midX, dy = (i & 2 ? h : 0) - midY; reach = Math.max(reach, Math.hypot((cs * dx + sn * dy) * 1.4, -sn * dx + cs * dy)); }
    const crossed = reach + (s.swell + COVER) * 1.4, settling = 1 - smooth(.2, .55, x), glow0 = Math.min(.5 * s.gather, 1);
    const from = r0 - s.soft, to = reach + (s.soft + s.swell) * 1.4;
    f[0] = midX; f[1] = midY; f[2] = Math.max(0, length / 2 - r0) * (1 - smooth(0, .45, moved));
    f[3] = since < 0 ? r0 + s.inhale * (1 - gathered) : r0 + (crossed + 100 - r0) * moved;
    f[4] = 1 + .4 * smooth(0, .5, moved); f[5] = t; f[6] = smooth(0, .05, x) * settling; f[7] = s.swell * smooth(0, .3, moved);
    f[8] = w; f[9] = h; f[10] = s.pull * gathered * (1 - smooth(0, .22, since));
    f[11] = since < 0 ? glow0 * gathered : (glow0 + (1 - glow0) * smooth(0, .07, x)) * settling;
    f[12] = from + (to - from) * CLEAR((since - s.linger) / s.rimFade);
    f[13] = s.rim * smooth(0, .1, x) * (1 - smooth(.9, 1, t / total));
    f[14] = turned; f[15] = 0; f[16] = 0; f[17] = since > 0 ? 1 : 0;
    f[18] = from + (to - from) * CLEAR((since - s.linger - s.hairLinger) / s.hairFade);
    return f[3] > crossed; // 整块都扫过去了
  }
  const lumpHash = (i, a, b) => { const v = Math.sin(i * a + b) * 43758.5453; return v - Math.floor(v); };
  function lumps(time, w, h, r, pulse, out) {
    const P = 4 * (Math.max(w / 2 - r, 0) + Math.max(h / 2 - r, 0) + .5 * Math.PI * r);
    for (let i = 0; i < 7; i++) {
      const a = lumpHash(i, 12.9898, 1.3), b = lumpHash(i, 78.233, 4.1), c = lumpHash(i, 39.425, 2.7);
      out[i * 3] = P * (i + .35 * a) / 7 + time * (-22 + 44 * b) * (1 + 2 * pulse);
      out[i * 3 + 1] = P / 7 * (.2 + .25 * c);
      out[i * 3 + 2] = (.2 + 2.6 * b) * (1 + (.25 + .3 * pulse) * Math.sin(time * (1.1 + 1.2 * a) * (1 + pulse) + i * 2.4));
    }
    return out;
  }

  /* ---------- 把页面上的字和图画成一张画 ---------- */
  function shape(ctx, x, y, w, h, r) { ctx.beginPath(); ctx.roundRect(x, y, w, h, Math.min(r, w / 2, h / 2)); }
  function glyphs(ctx, svg, box, color) {
    const vb = svg.viewBox.baseVal, k = box.width / (vb.width || 24), n = (e, a) => Number(e.getAttribute(a) || 0);
    ctx.save(); ctx.translate(box.left, box.top); ctx.scale(k, k);
    ctx.strokeStyle = color; ctx.lineWidth = parseFloat(svg.getAttribute("stroke-width")) || 1.9; ctx.lineCap = ctx.lineJoin = "round";
    for (const e of svg.querySelectorAll("path,rect,circle,line,polyline")) {
      const p = new Path2D(e.localName === "path" ? e.getAttribute("d") : undefined);
      if (e.localName === "rect") p.roundRect(n(e, "x"), n(e, "y"), n(e, "width"), n(e, "height"), n(e, "rx"));
      else if (e.localName === "circle") p.arc(n(e, "cx"), n(e, "cy"), n(e, "r"), 0, 7);
      else if (e.localName === "line") { p.moveTo(n(e, "x1"), n(e, "y1")); p.lineTo(n(e, "x2"), n(e, "y2")); }
      else if (e.localName === "polyline") (e.getAttribute("points").match(/[-\d.]+/g) || []).forEach((v, i, all) => { if (i % 2) p[i === 1 ? "moveTo" : "lineTo"](Number(all[i - 1]), Number(v)); });
      ctx.stroke(p);
    }
    ctx.restore();
  }
  const range = document.createRange();
  function words(ctx, node, cs, cut) {
    const text = node.nodeValue; if (!text.trim()) return;
    range.selectNodeContents(node);
    const all = range.getBoundingClientRect(); if (!all.width || cut.done) return;
    ctx.font = `${cs.fontStyle} ${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`; ctx.fillStyle = cs.color; ctx.textBaseline = "alphabetic";
    const m = ctx.measureText("字g"), up = m.fontBoundingBoxAscent, base = all.top + (all.height - up - m.fontBoundingBoxDescent) / 2 + up;
    if (cs.letterSpacing === "normal" && all.right <= cut.right + .5) { ctx.fillText(text, all.left, base); return; }
    // 有字距或要省略：一个字一个字照着页面上的位置画
    const room = cut.right - (cut.dots ? ctx.measureText("…").width : 0);
    let end = all.left;
    for (let i = 0; i < text.length;) {
      const ch = String.fromCodePoint(text.codePointAt(i)); range.setStart(node, i); range.setEnd(node, i += ch.length);
      const r = range.getBoundingClientRect(); if (!r.width) continue;
      if (cut.dots && r.right > room + .5) { ctx.fillText("…", end, base); cut.done = true; return; }
      ctx.fillText(ch, r.left, base); end = r.right;
    }
  }
  function draw(ctx, el, cut, alpha) {
    const cs = getComputedStyle(el); if (cs.display === "none" || cs.visibility === "hidden") return;
    const box = el.getBoundingClientRect(), svg = el.localName === "svg";
    if (cs.display !== "contents" && !svg && box.width && box.height && !/^rgba\(.*, 0\)$|transparent/.test(cs.backgroundColor)) {
      ctx.save(); ctx.shadowColor = "transparent"; ctx.fillStyle = cs.backgroundColor; shape(ctx, box.left, box.top, box.width, box.height, parseFloat(cs.borderTopLeftRadius) || 0); ctx.fill(); ctx.restore();
    }
    if (svg) { glyphs(ctx, el, box, cs.color); return; }
    if (el.localName === "img") { if (el.complete && el.naturalWidth) ctx.drawImage(el, box.left, box.top, box.width, box.height); return; }
    if (cs.textOverflow === "ellipsis" && el.scrollWidth > el.clientWidth) cut = { right: box.right, dots: true, done: false };
    for (const n of el.childNodes) if (n.nodeType === 3) words(ctx, n, cs, cut); else if (n.nodeType === 1) draw(ctx, n, cut);
  }
  /** 给 `host` 里的内容拍一张：以 `root` 的左上角为原点。同步完成，换字之前拍旧的，换完拍新的。 */
  function take(root, host) {
    const box = root.getBoundingClientRect(), k = Math.min(g.devicePixelRatio || 1, 3), c = document.createElement("canvas");
    if (!box.width || !box.height) return null;
    c.width = Math.max(1, Math.round(box.width * k)); c.height = Math.max(1, Math.round(box.height * k));
    c.style.cssText = "position:absolute;width:0;height:0;-webkit-font-smoothing:" + (getComputedStyle(host).webkitFontSmoothing || "auto"); root.append(c); // 放进页面里，字的粗细才和真字一样
    const ctx = c.getContext("2d"); ctx.setTransform(k, 0, 0, k, -box.left * k, -box.top * k);
    const shade = getComputedStyle(host).textShadow.match(/^(rgba?\([^)]*\)) ([-\d.]+)px ([-\d.]+)px ([-\d.]+)px/);
    if (shade) { ctx.shadowColor = shade[1]; ctx.shadowOffsetX = shade[2] * k; ctx.shadowOffsetY = shade[3] * k; ctx.shadowBlur = shade[4] * k; }
    host.classList.add("capturing");
    try {
      for (const n of host.children) draw(ctx, n, { right: Infinity });
    } finally {
      host.classList.remove("capturing");
      c.remove();
    }
    return { canvas: c, w: box.width, h: box.height };
  }

  /* ---------- 画布 ---------- */
  class Painter {
    constructor() {
      const c = this.canvas = document.createElement("canvas"); c.className = "wave"; c.dataset.live = ""; c.setAttribute("aria-hidden", "true");
      const gl = this.gl = c.getContext("webgl2", { alpha: true, premultipliedAlpha: true, antialias: false, depth: false, stencil: false });
      if (!gl) return;
      this.main = this.program(MAIN); this.blur = this.program(BLUR); this.copy = this.program(COPY);
      gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
      this.f = new Float32Array(19); this.l = new Float32Array(21); this.made = [];
      this.blank = this.texture(1, 1);
    }
    program(frag) {
      const gl = this.gl, p = gl.createProgram();
      for (const [type, src] of [[gl.VERTEX_SHADER, VERT], [gl.FRAGMENT_SHADER, frag]]) { const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s); gl.attachShader(p, s); }
      gl.bindAttribLocation(p, 0, "aPos"); gl.linkProgram(p);
      if (!gl.getProgramParameter(p, gl.LINK_STATUS) && !gl.isContextLost()) throw new Error("wave: " + gl.getProgramInfoLog(p) + gl.getAttachedShaders(p).map(s => gl.getShaderInfoLog(s)).join(""));
      const at = {}; return { p, at: n => n in at ? at[n] : (at[n] = gl.getUniformLocation(p, n)) };
    }
    texture(w, h, source) {
      const gl = this.gl, t = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
      if (source) { gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source); gl.generateMipmap(gl.TEXTURE_2D); }
      else gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, source ? gl.LINEAR_MIPMAP_LINEAR : gl.LINEAR);
      for (const x of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, x, gl.CLAMP_TO_EDGE);
      return t;
    }
    soften(sharp, w, h, sigma) {
      const gl = this.gl, f = Math.max(1, Math.round(sigma / 5)), dw = Math.max(1, Math.round(w / f)), dh = Math.max(1, Math.round(h / f)), fb = gl.createFramebuffer();
      const a = this.texture(dw, dh), b = this.texture(dw, dh), pass = (p, from, to) => {
        gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, to, 0); gl.bindTexture(gl.TEXTURE_2D, from); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); };
      gl.bindFramebuffer(gl.FRAMEBUFFER, fb); gl.viewport(0, 0, dw, dh); gl.activeTexture(gl.TEXTURE0);
      gl.useProgram(this.copy.p); gl.uniform1i(this.copy.at("uTex"), 0); gl.uniform1f(this.copy.at("uLod"), Math.log2(f)); pass(this.copy, sharp, a);
      gl.useProgram(this.blur.p); gl.uniform1i(this.blur.at("uTex"), 0); gl.uniform1f(this.blur.at("uSigma"), Math.max(sigma / f, .01));
      gl.uniform2f(this.blur.at("uStep"), 1 / dw, 0); pass(this.blur, a, b);
      gl.uniform2f(this.blur.at("uStep"), 0, 1 / dh); pass(this.blur, b, a);
      gl.bindFramebuffer(gl.FRAMEBUFFER, null); gl.deleteFramebuffer(fb); gl.deleteTexture(b);
      return a;
    }
    load(pic) {
      if (!pic) return [this.blank, this.blank, this.blank];
      const { canvas: c, w } = pic, k = c.width / w * this.K, sharp = this.texture(0, 0, c), out = [sharp, this.soften(sharp, c.width, c.height, NEAR * k), this.soften(sharp, c.width, c.height, STYLE.blur * k)];
      this.made.push(...out); return out;
    }
    free() { for (const t of this.made) this.gl.deleteTexture(t); this.made = []; }
    set(before, after, palette, w, h, s, radius, K) {
      this.K = K;
      const gl = this.gl, m = this.main, F = (n, v) => gl.uniform1f(m.at(n), v), pal = PALETTES[palette] || PALETTES.colorful;
      this.free();
      const tex = [...this.load(before), ...this.load(after)];
      gl.useProgram(m.p); gl.disable(gl.BLEND);
      tex.forEach((t, i) => { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, t); gl.uniform1i(m.at(["uC0", "uC1", "uC2", "uR0", "uR1", "uR2"][i]), i); });
      const b = before || after || { w, h }, a = after || b;
      gl.uniform2f(m.at("uSizeC"), b.w / this.K, b.h / this.K); gl.uniform2f(m.at("uSizeR"), a.w / this.K, a.h / this.K);
      gl.uniform1i(m.at("uRound"), 1); gl.uniform1i(m.at("uLens"), 1);
      F("uAmplitude", s.amplitude); F("uLensWidth", s.lensWidth); F("uAberration", s.aberration); F("uBlur", s.blur); F("uBlurAhead", s.blurAhead); F("uBlurBehind", s.blurBehind); F("uNear", NEAR);
      F("uLead", s.lead); F("uTail", s.tail); F("uStrength", s.strength); F("uRimWidth", s.rimWidth); F("uRimSoftness", s.soft); F("uCorner", radius / this.K); F("uUneven", s.uneven); F("uPulse", s.pulse);
      F("uHairW", s.hairW); F("uHairO", s.hairO); F("uHairWhite", s.hairWhite); F("uLight", 0);
      gl.uniform3fv(m.at("uPal"), new Float32Array(pal[0].flatMap(oklab))); gl.uniform1i(m.at("uPalCount"), pal[0].length);
      gl.uniform3fv(m.at("uAhead"), oklab(pal[1])); gl.uniform3fv(m.at("uBehind"), oklab(pal[2]));
    }
    frame(w, h, k, seen, cleared, s, radius) {
      const gl = this.gl, m = this.main, c = this.canvas, pw = Math.round(w * k), ph = Math.round(h * k), base = c.height - ph;
      gl.viewport(0, 0, c.width, c.height); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT); gl.viewport(0, base, pw, ph);
      gl.uniform2f(m.at("uSize"), w / this.K, h / this.K); gl.uniform2f(m.at("uPx"), pw, ph); gl.uniform1f(m.at("uBase"), base);
      gl.uniform1f(m.at("uFloor"), seen ? 1 : 0); gl.uniform1i(m.at("uContent"), cleared ? 0 : 1);
      gl.uniform1fv(m.at("uF"), this.f);
      gl.uniform3fv(m.at("uLumps"), lumps(this.f[5], w / this.K, h / this.K, radius / this.K, s.pulse, this.l));
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    }
  }

  const pool = [], runs = new Map(), still = g.matchMedia("(prefers-reduced-motion: reduce)");
  let raf = 0, dead = false;
  function painter() {
    if (dead) return null;
    let p = pool.find(x => !x.busy);
    if (p?.gl.isContextLost()) { pool.splice(pool.indexOf(p), 1); p = null; }
    if (!p) {
      if (pool.length > 3) return null;
      try { p = new Painter(); } catch (e) { console.warn(e); dead = true; return null; }
      if (!p.gl) { dead = true; return null; }
      pool.push(p);
    }
    return p;
  }
  function stop(root) {
    const r = runs.get(root); if (!r) return;
    runs.delete(root); r.p.busy = false; r.p.free(); r.p.canvas.remove(); r.host?.classList.remove("in-wave");
  }
  function step(now) {
    raf = 0;
    for (const [root, r] of runs) {
      if (!root.isConnected || !root.offsetWidth) { stop(root); continue; }
      r.at ??= now;
      const t = Math.max(0, (now - r.at) / 1000 - r.delay), w = root.offsetWidth, h = root.offsetHeight;
      if (t >= r.total) { stop(root); continue; }
      const cleared = front(t, r.src, w / r.K, h / r.K, r.s, r.side, r.p.f), seen = !!r.host && !(cleared && r.p.f[6] <= 0);
      const turn = seen !== r.seen;
      if (r.host && turn) { r.seen = seen; r.host.classList.toggle("in-wave", seen); }
      if (!seen && !turn && cleared && (r.odd = !r.odd)) continue; // 只剩边上的颜色慢慢散，隔一帧画一次就够顺
      const c = r.p.canvas, k = r.k, W = Math.round(w * k), H = Math.round(h * k);
      if (c.width < W || c.height < H) { c.width = Math.max(c.width, W); c.height = Math.max(c.height, H); c.style.width = c.width / k + "px"; c.style.height = c.height / k + "px"; }
      r.p.frame(w, h, k, seen, cleared, r.s, r.radius);
    }
    if (runs.size) raf = requestAnimationFrame(step);
  }
  /** 在 `root` 上走一道波。`from` 是发出光波的那个元素；`host` 里的内容会被折弯，`before` 是换字前拍的那张。 */
  function play(root, o = {}) {
    if (still.matches || document.hidden || !root?.offsetWidth) return false;
    stop(root);
    const p = painter(); if (!p) return false;
    const box = root.getBoundingClientRect(), k = Math.min(g.devicePixelRatio || 1, 3), w = box.width, h = box.height, fit = clamp(Math.sqrt(Math.max(w, h) / 180), .5, 1), K = SCALE * fit, s = { ...STYLE, uneven: STYLE.uneven * fit * fit, ...o.style };
    const side = w >= h, f = o.from?.getBoundingClientRect(), radius = Math.min(parseFloat(getComputedStyle(root).borderTopLeftRadius) || 0, w / 2, h / 2);
    const src = f?.width ? { x: (f.left - box.left) / K, y: (f.top - box.top) / K, w: f.width / K, h: f.height / K } : side ? { x: -h / 2 / K, y: 0, w: h / K, h: h / K } : { x: 0, y: -w / 2 / K, w: w / K, h: w / K };
    const after = o.host ? o.after || take(root, o.host) : null, c = p.canvas, W = Math.max(w, o.before?.w || 0, o.width || 0), H = Math.max(h, o.before?.h || 0);
    p.busy = true; c.width = Math.ceil(W * k); c.height = Math.ceil(H * k); c.style.width = c.width / k + "px"; c.style.height = c.height / k + "px";
    p.set(o.before || after, after, o.palette, w, h, s, radius, K);
    root.append(c);
    runs.set(root, { p, k, K, s, side, src, radius, host: o.host, seen: !!o.host, total: TOTAL(s), delay: o.delay || 0 });
    o.host?.classList.add("in-wave");
    if (!raf) raf = requestAnimationFrame(step);
    return true;
  }
  /* ---------- 干活时玻璃里的微光 ----------
     和光波同一套颜色，两团很淡的光贴着玻璃上下沿来回漂。每团画成一张图，之后只移动图层，不再重画。 */
  const srgb = ([L, a, b]) => {
    const l = (L + .3963377774 * a + .2158037573 * b) ** 3, m = (L - .1055613458 * a - .0638541728 * b) ** 3, s = (L - .0894841775 * a - 1.291485548 * b) ** 3;
    return [4.0767416621 * l - 3.3077115913 * m + .2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - .3413193965 * s, -.0041960863 * l - .7034186147 * m + 1.707614701 * s]
      .map(v => 255 * (v = clamp(v, 0, 1), v <= .0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - .055));
  };
  const mists = {};
  function mist(side, second) {
    const key = side + "" + second; if (mists[key]) return mists[key];
    const long = 420, thick = 68, c = document.createElement("canvas"); c.width = side ? thick : long; c.height = side ? long : thick;
    const ctx = c.getContext("2d"), im = ctx.createImageData(c.width, c.height), pal = PALETTES.colorful[0].map(oklab), order = second ? [6, 5, 1, 2] : [4, 3, 2, 5];
    for (let i = 0; i < long; i++) {
      const x = i / (long - 1), u = clamp((x - .14) / .72, 0, .9999) * 3, k = Math.floor(u), f = smooth(0, 1, u - k), A = pal[order[k]], B = pal[order[k + 1]];
      const rgb = srgb(A.map((v, n) => (v + (B[n] - v) * f) * (n ? 1.12 : 1))), body = Math.sin(Math.PI * x) ** 2.2;
      for (let j = 0; j < thick; j++) {
        const y = j / (thick - 1), up = y * 34, down = (1 - y) * 34, lean = .5 + .5 * Math.sin(x * 7 + (second ? 2.4 : 0)); // 上沿亮的地方下沿就暗一点，不是一圈匀边
        const glow = .03 + .97 * Math.max(Math.exp(-((up / 7) ** 2)) * (.35 + .65 * lean), Math.exp(-((down / 7) ** 2)) * (1 - .65 * lean)); // 只贴着边亮，中间留空，不盖住玻璃的通透
        const at = 4 * (side ? i * thick + j : j * long + i);
        im.data[at] = rgb[0]; im.data[at + 1] = rgb[1]; im.data[at + 2] = rgb[2]; im.data[at + 3] = 255 * body * glow + Math.random() - .5;
      }
    }
    ctx.putImageData(im, 0, 0);
    return mists[key] = `url(${c.toDataURL()})`;
  }
  function hum(side) {
    const el = document.createElement("i"); el.className = "hum"; el.dataset.live = ""; el.setAttribute("aria-hidden", "true");
    el.side = side;
    for (const second of [false, true]) { const m = document.createElement("i"); m.style.backgroundImage = mist(side, second); el.append(m); }
    return el;
  }
  g.ABWave = { take, play, stop, hum, warm: () => { const p = still.matches ? null : painter(); if (p) { p.busy = true; painter(); p.busy = false; } } /* 空闲时先备好两块画布，第一道波才不会卡 */, get busy() { return runs.size; }, STYLE };
})(window);
