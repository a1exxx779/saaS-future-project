/** The programs the graphics card runs for the 3D view (GLSL ES 3.00). Colours are light, from 0 up; see paletteLight. */
/* Blocks, tiles and platforms: one box or six-sided prism, drawn many times. `uRise` lets them grow while a cluster opens. */
export const SOLID_VS = `#version 300 es
layout(location=0) in vec3 aPos; layout(location=1) in vec3 aNor; layout(location=2) in vec2 aUv; layout(location=3) in float aCap;
layout(location=4) in vec4 iPosRot; layout(location=5) in vec4 iSizeDelay; layout(location=6) in vec4 iColor; layout(location=7) in vec4 iGlow; layout(location=8) in vec4 iMode;
uniform mat4 uVP; uniform float uFlip, uRise, uFade, uTime, uHover, uSkip;
out vec3 vWorld, vNor, vColor, vGlow; out vec2 vUv, vDim; out float vEdge, vFill, vWin, vFade, vHot, vTop;
void main(){
  float up = uRise >= 1.0 ? 1.0 : clamp((uRise * 1.7 - iSizeDelay.w * 0.7) , 0.0, 1.0); up = 1.0 - pow(1.0 - up, 3.0);
  vec3 size = iSizeDelay.xyz; vec3 p = aPos * size; float c = cos(iPosRot.w), s = sin(iPosRot.w);
  p = vec3(c*p.x + s*p.z, p.y, -s*p.x + c*p.z); vNor = vec3(c*aNor.x + s*aNor.z, aNor.y, -s*aNor.x + c*aNor.z);
  vec3 at = iPosRot.xyz; at.y = (at.y + size.y * 0.5) * up - size.y * 0.5 * up; p.y = p.y * up + size.y * 0.5 * up; p += at;
  vec3 a = abs(aNor); vDim = aCap > 0.5 ? vec2(99.0, size.x * 0.87) : (a.y > 0.5 ? size.xz : (a.x > 0.5 && a.z < 0.01 ? size.zy : vec2(aCap < -0.5 ? size.x * 0.5 : size.x, size.y)));
  vTop = aCap > 0.5 && size.x > 10.0 ? 1.0 : 0.0; vWorld = p; vUv = aUv; vColor = iColor.rgb; vGlow = iGlow.rgb; vEdge = iColor.a; vFill = iGlow.a; vWin = iMode.x;
  float me = step(abs(iMode.y - uHover), 0.25) * step(-0.5, uHover); vHot = me; vFade = (abs(iMode.y - uSkip) < 0.25 && uSkip > -0.5) ? 0.0 : uFade;
  if (iMode.z > 0.0) vFill *= 0.72 + 0.28 * sin(uTime * 2.4 + iMode.w);
  gl_Position = uVP * vec4(p.x, p.y * uFlip, p.z, 1.0);
  if (up <= 0.001 || vFade < 0.02) gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
}`;
export const SOLID_FS = `#version 300 es
precision highp float;
in vec3 vWorld, vNor, vColor, vGlow; in vec2 vUv, vDim; in float vEdge, vFill, vWin, vFade, vHot; in float vTop;
uniform vec3 uEye, uFog; uniform float uFlip, uFogD; out vec4 o;
void main(){
  vec3 n = normalize(vNor), v = normalize(uEye - vec3(vWorld.x, vWorld.y, vWorld.z)), l = normalize(vec3(0.45, 0.8, 0.35)), h = normalize(l + v);
  float diff = max(dot(n, l), 0.0), rim = pow(1.0 - max(dot(n, v), 0.0), 4.0);
  vec3 col = vColor * (0.50 + 0.25 * n.y + 1.5 * diff) + vec3(0.55, 0.75, 1.0) * (pow(max(dot(n, h), 0.0), 48.0) * 0.05 + rim * 0.03);
  vec2 d = min(vUv, 1.0 - vUv) * vDim; float e = min(d.x, d.y), w = fwidth(e) * 1.1 + 0.012;
  float line = 1.0 - smoothstep(w * 0.35, w * 1.6, e);
  col *= 0.78 + 0.22 * smoothstep(0.0, 0.35, e);
  col += vGlow * (line * vEdge + vFill * (0.45 + 0.55 * smoothstep(0.0, 0.5, vUv.y)));
  if (vWin > 0.0 && abs(n.y) < 0.5) { float y = fract(vWorld.y / 0.62); float slit = smoothstep(0.42, 0.47, y) * (1.0 - smoothstep(0.53, 0.58, y)) * smoothstep(0.08, 0.14, min(d.x, 1.0)); float far = clamp(1.0 - fwidth(vWorld.y / 0.62) * 2.2, 0.0, 1.0); col += vGlow * slit * vWin * far; }
  if (vTop > 0.5) { // rings on a platform, like plates laid from the middle
    float q = (vUv.y - 0.5) * vDim.y, s = abs(fract(q / 1.35) - 0.5) * 1.35, ww = fwidth(q); float ring = 1.0 - smoothstep(ww * 0.4, ww * 1.5, 0.675 - s);
    col += vec3(0.007, 0.018, 0.027) * ring * clamp(1.0 - ww * 1.6, 0.0, 1.0); col += vGlow * 0.030 * smoothstep(0.62, 1.0, vUv.y); }
  col += vHot * (vec3(0.05, 0.16, 0.19) + line * vec3(0.1, 0.75, 0.9));
  float dist = length(uEye - vWorld); col = mix(col, uFog, 1.0 - exp(-pow(dist * uFogD, 2.0)));
  if (uFlip < 0.0) col *= 0.75 * exp(-vWorld.y * 0.16);
  o = vec4(mix(uFog, col, vFade), 1.0);
}`;

/* The dark floor with its grid. It lets the mirrored pieces below it shine through a little. */
export const FLOOR_VS = `#version 300 es
layout(location=0) in vec2 aPos; uniform mat4 uVP; uniform vec3 uCenter; out vec3 vW;
void main(){ vW = vec3(aPos.x * 420.0 + uCenter.x, 0.0, aPos.y * 420.0 + uCenter.z); gl_Position = uVP * vec4(vW, 1.0); }`;
export const FLOOR_FS = `#version 300 es
precision highp float; in vec3 vW; uniform vec3 uEye, uFog, uCenter; uniform float uFogD; out vec4 o;
float grid(vec2 p, float s){ vec2 g = abs(fract(p / s - 0.5) - 0.5) * s; vec2 w = fwidth(p); vec2 l = 1.0 - smoothstep(w * 0.4, w * 1.5, g); return max(l.x, l.y) * clamp(1.0 - max(w.x, w.y) / s * 3.0, 0.0, 1.0); }
void main(){
  float r = length(vW.xz - uCenter.xz), dist = length(uEye - vW);
  vec3 col = vec3(0.0042, 0.0062, 0.0125) + vec3(0.020, 0.052, 0.070) * (grid(vW.xz, 6.5) * 0.42 + grid(vW.xz, 32.5) * 0.75) * exp(-r * 0.016);
  float f = 1.0 - exp(-pow(dist * uFogD, 2.0)); vec3 v = normalize(uEye - vW);
  o = vec4(mix(col, uFog, f), mix(0.94, 0.70, pow(1.0 - v.y, 3.0)) + f * 0.3);
}`;

/* Light: a spark that faces the camera (0), a standing beam (1), or light on the floor (2). */
export const GLOW_VS = `#version 300 es
layout(location=0) in vec2 aPos; layout(location=4) in vec4 iPos; layout(location=5) in vec4 iSize; layout(location=6) in vec4 iColor;
uniform mat4 uVP; uniform vec3 uRight, uUp; uniform float uRise, uFade, uSkip; out vec2 vP; out vec4 vC; flat out int vK;
void main(){ vK = int(iPos.w); vP = aPos * 2.0; vec3 p = iPos.xyz; vC = iColor; vC.rgb *= uFade * uRise * ((abs(iSize.w - uSkip) < 0.25 && uSkip > -0.5) ? 0.0 : 1.0);
  if (vK == 2) p += vec3(aPos.x * iSize.x, 0.04, aPos.y * iSize.y); else if (vK == 1) p += uRight * aPos.x * iSize.x + vec3(0.0, (aPos.y + 0.5) * iSize.y, 0.0); else p += (uRight * aPos.x + uUp * aPos.y) * iSize.x;
  gl_Position = uVP * vec4(p, 1.0); }`;
export const GLOW_FS = `#version 300 es
precision highp float; in vec2 vP; in vec4 vC; flat in int vK; out vec4 o;
void main(){ float a; if (vK == 1) { float x = exp(-vP.x * vP.x * 9.0) - 0.0001; a = x * pow(clamp(0.5 - vP.y * 0.5, 0.0, 1.0), 1.7) * smoothstep(-1.0, -0.92, vP.y); } else { float r = length(vP); a = pow(max(1.0 - r, 0.0), vK == 2 ? 2.2 : 2.8); }
  o = vec4(vC.rgb * a * vC.a, 0.0); }`;

/* The arcs from failing pods to their nodes, a fixed number of pixels wide, with a pulse running along them. */
export const LINE_VS = `#version 300 es
layout(location=0) in vec2 aPos; layout(location=4) in vec4 iA; layout(location=5) in vec4 iB; layout(location=6) in vec4 iColor;
uniform mat4 uVP; uniform vec2 uRes; uniform float uRise; out float vT, vS; out vec4 vC;
void main(){ float e = aPos.x + 0.5; vec4 a = uVP * vec4(iA.xyz, 1.0), b = uVP * vec4(iB.xyz, 1.0), p = mix(a, b, e); vec2 d = normalize((b.xy / b.w - a.xy / a.w) * uRes + 1e-5); p.xy += vec2(-d.y, d.x) * aPos.y * iColor.a * 2.0 / uRes * p.w; vS = aPos.y * 2.0; vT = mix(iA.w, iB.w, e); vC = vec4(iColor.rgb, 1.0); gl_Position = uRise > 0.55 ? p : vec4(2.0); vC.rgb *= smoothstep(0.55, 1.0, uRise); }`;
export const LINE_FS = `#version 300 es
precision highp float; in float vT, vS; in vec4 vC; uniform float uTime; out vec4 o;
void main(){ float core = exp(-vS * vS * 5.0); float pulse = pow(0.5 + 0.5 * cos((vT - uTime * 0.35) * 6.2832 * 2.0), 24.0); o = vec4(vC.rgb * core * (0.42 + pulse * 1.6), 0.0); }`;

/* The bright parts are blurred at three sizes and added back: that is the glow. Then the light becomes screen colours. */
export const POST_VS = `#version 300 es
layout(location=0) in vec2 aPos; out vec2 vUv; void main(){ vUv = aPos + 0.5; gl_Position = vec4(aPos * 2.0, 0.0, 1.0); }`;
export const BLUR_FS = `#version 300 es
precision highp float; in vec2 vUv; uniform sampler2D uTex; uniform vec2 uDir; uniform float uCut; out vec4 o;
void main(){ vec3 c = vec3(0.0); float t = 0.0; for (int i = -6; i <= 6; i++) { float w = exp(-float(i*i) / 14.0); vec3 s = texture(uTex, vUv + uDir * float(i)).rgb; if (uCut > 0.0) { float m = max(s.r, max(s.g, s.b)); s *= smoothstep(uCut, uCut * 2.6, m); s = min(s, vec3(4.0)); } c += s * w; t += w; } o = vec4(c / t, 1.0); }`;
export const FINAL_FS = `#version 300 es
precision highp float; in vec2 vUv; uniform sampler2D uTex, uB1, uB2, uB3; out vec4 o;
void main(){ vec3 c = texture(uTex, vUv).rgb + texture(uB1, vUv).rgb * 0.34 + texture(uB2, vUv).rgb * 0.40 + texture(uB3, vUv).rgb * 0.46; vec2 q = vUv - 0.5; c *= 1.0 - dot(q, q) * 0.62;
  c = c * (2.51 * c + 0.03) / (c * (2.43 * c + 0.59) + 0.14); c = pow(clamp(c, 0.0, 1.0), vec3(1.0 / 2.2));
  c += (fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - 0.5) / 255.0; o = vec4(c, 1.0); }`;
