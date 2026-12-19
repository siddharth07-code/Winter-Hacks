const wordmarkField = /* glsl */ `
  uniform vec4 uWordRect;
  uniform vec2 uPointer;
  uniform float uForce;
  uniform float uAspect;
  uniform float uStage;
  uniform float uTitleIntro;
  uniform float uHasWord;

  vec2 wordBend(vec2 position) {
    vec2 delta = position - uPointer;
    vec2 physical = delta * vec2(uAspect, 1.);
    float gravity = exp(-dot(physical, physical) * 18.) * uForce;
    return (-delta * .083 + vec2(-physical.y / uAspect, physical.x) * .018) * gravity;
  }

  float titleInk() {
    return uHasWord * smoothstep(.68, .98, uTitleIntro) * (1. - smoothstep(.04, .28, uStage));
  }
`;

const wordmarkMask = /* glsl */ `
  uniform sampler2D uWordMask;
  float inkAt(vec2 ndc) {
    vec2 uv = (ndc - wordBend(ndc) - uWordRect.xy) / uWordRect.zw + .5;
    if (any(lessThan(uv, vec2(0.))) || any(greaterThan(uv, vec2(1.)))) return 0.;
    return texture2D(uWordMask, uv).a;
  }
`;

export const wordmarkVertex = /* glsl */ `
  uniform vec4 uWordRect;
  varying vec2 vScreen;
  void main() {
    vScreen = uWordRect.xy + position.xy * (uWordRect.zw + vec2(.035, .040));
    gl_Position = vec4(vScreen, 0., 1.);
  }
`;

export const wordmarkFragment = /* glsl */ `
  ${wordmarkField}
  ${wordmarkMask}
  varying vec2 vScreen;
  void main() {
    float alpha = inkAt(vScreen) * titleInk();
    if (alpha < .004) discard;
    gl_FragColor = vec4(.9412, .9294, .8941, alpha);
  }
`;

export const vertexShader = /* glsl */ `
  attribute vec3 aGraph;
  attribute vec3 aLattice;
  attribute vec3 aFinale;
  attribute vec3 aMeta;
  attribute vec3 aWord;
  ${wordmarkField}
  uniform float uDive;
  uniform float uTime;
  uniform float uOrbitPhase;
  uniform float uDpr;
  varying float vSeed;
  varying float vDepth;
  varying float vRisk;
  varying float vPulse;
  varying float vAlpha;
  varying float vSource;
  varying float vGold;
  varying float vStreak;
  varying vec2 vDirection;
  varying float vGlyph;
  varying float vSymbol;
  varying float vAbsorption;
  varying float vTitle;
  varying float vBehind;

  vec3 horizon(vec3 orbit, float seed, out float fade, out float gold, out float sink) {
    float stream = fract(orbit.y - uTime * (.034 + .021 * seed) + 1.);
    float radius = 1.12 + mix(3.53, 1.36, step(.82, seed)) * pow(stream, 1.41);
    float phase = orbit.x + uOrbitPhase + 1.4 / (radius + .35);
    vec2 orbitDirection = vec2(cos(phase), sin(phase));
    float rear = smoothstep(.01, .98, orbitDirection.y);
    float front = smoothstep(.10, .97, -orbitDirection.y);
    float fold = rear * (.83 + .72 * (1. - stream)) * (.52 + .54 * seed);
    float underfold = front * (.30 + .31 * (1. - stream)) * (1. - .46 * seed);
    float inclination = (.26 * floor(seed * 5.) / 4. - .13) * (.60 + .40 * stream);
    float thickness = orbit.z * (.29 + stream * .71);
    vec2 plane = vec2(radius * orbitDirection.x,
      radius * (orbitDirection.y * .49 + orbitDirection.x * inclination) + fold - underfold + thickness);
    plane.y += .26 * sin(plane.x * .77) * (1. - rear);

    // This radial remapping keeps a shadow while bending the visible sheet around it.
    float distance = length(plane);
    float curved = sqrt(dot(plane, plane) + 1.74 * exp(-.40 * dot(plane, plane)));
    plane *= curved / max(distance, .12);
    plane = mat2(.980, .199, -.199, .980) * plane;

    fade = smoothstep(.015, .105, stream) * (1. - smoothstep(.89, 1., stream))
      * smoothstep(.10, .28, distance) * (1. - .36 * stream);
    float filament = pow(.5 + .5 * cos(stream * 43. - phase * 2. + .8 * sin(phase * 2.)), 5.);
    fade *= .69 + .31 * filament;
    float rimDistance = (curved - 1.43) * 7.7;
    float rim = exp(-rimDistance * rimDistance);
    float azimuth = atan(plane.y, plane.x);
    float crest = .30 + .70 * pow(max(0., cos(azimuth - 2.12)), 4.)
      + .52 * pow(max(0., cos(azimuth + .87)), 7.);
    gold = clamp(rim * crest * (1.55 * smoothstep(.53, .93, seed)), 0., 1.);
    sink = 1. - smoothstep(.04, .35, stream);
    return vec3(plane, orbitDirection.y * radius * .36 + orbit.z * .47);
  }

  vec2 rotate(vec2 point, float radians) {
    float s = sin(radians);
    float c = cos(radians);
    return mat2(c, s, -s, c) * point;
  }

  void main() {
    float graphPhase = smoothstep(.23, .98, uStage);
    float latticePhase = smoothstep(2., 3., uStage);
    float finalePhase = smoothstep(3., 4., uStage);
    float riskPhase = smoothstep(1.04, 1.92, uStage) * (1. - latticePhase);
    float seed = aMeta.x;
    float ambient = step(.5, aMeta.z);
    float near = step(1.5, aMeta.z);
    float foldLight = 0.;
    float finaleLight = 0.;
    float flowFade = 1.;
    float finaleFade = 1.;
    float sink = 0.;
    float finaleSink = 0.;
    vec3 start = position;
    vec3 end = aFinale;
    #ifndef QY_LINES
      if (ambient < .5 && uStage < .98) start = horizon(position, seed, flowFade, foldLight, sink);
      if (ambient < .5 && uStage > 3.) end = horizon(aFinale, seed, finaleFade, finaleLight, finaleSink) * vec3(.87, .88, .84);
    #endif
    vec3 p = mix(start, aGraph, graphPhase);
    p = mix(p, aLattice, latticePhase);
    p = mix(p, end, finalePhase);
    #ifndef QY_LINES
      if (ambient > .5) {
        float drift = uTime * mix(.026, -.081, near) * (1.3 - seed * 2.);
        p.xy = mat2(cos(drift), sin(drift), -sin(drift), cos(drift)) * p.xy;
        p.xy += uPointer * uForce * mix(-.075, .21, near);
        float foreground = near * step(.65, fract(seed * 967.7));
        p.y *= mix(1., .19, foreground * (1. - graphPhase));
        if (uDive > 0.) {
          float passage = .49 + 1.71 * fract(seed * 173.1 + uDive * .24);
          p.xy = mix(p.xy, normalize(p.xy) * passage, uDive * uDive);
        }
      }
    #endif
    float transition = sin(fract(uStage) * 3.14159);
    p.z += transition * (.4 + .45 * seed) * sin(seed * 62.8 + uTime * 1.15);
    p.y += mix(.08, .06, graphPhase) * (1. - finalePhase);
    p.z += uDive * (.36 + .61 * seed);
    float small = 1. - smoothstep(.5, .82, uAspect);
    p.xy *= 1. - .20 * small * graphPhase * (1. - finalePhase);
    p.y += .38 * small * graphPhase * (1. - finalePhase);

    vec4 screen = projectionMatrix * modelViewMatrix * vec4(p, 1.);
    vStreak = uDive * (.43 + seed * .57);
    screen.xy *= 1. + vStreak * (.27 + .29 * (1. - graphPhase));

    vec2 delta = screen.xy / max(screen.w, .025) - uPointer;
    vec2 aspectDelta = vec2(delta.x * uAspect, delta.y);
    float lens = exp(-dot(aspectDelta, aspectDelta) * 9.5) * uForce;
    vec2 pull = -delta * .38 + vec2(-aspectDelta.y / uAspect, aspectDelta.x) * .14;
    screen.xy += (pull + vec2(0., .038 * sin(p.x * 4. + uTime * 3.))) * lens * screen.w;

    vGold = foldLight * (1. - graphPhase) + .72 * finaleLight * finalePhase;
    float horizonPresence = max(1. - graphPhase, finalePhase);
    vTitle = 0.;
    vGlyph = 0.;
    vBehind = 1. - near;
    vSymbol = floor(fract(seed * 1713.63) * 16.);
    vAbsorption = mix(sink, finaleSink, finalePhase);
    #ifndef QY_LINES
      float orbitGlyph = step(.996, fract(seed * 587.21)) * (1. - ambient) * horizonPresence;
      float signatureGlyph = 0.;
      if (uHasWord > .5 && aWord.z > .5 && uStage < .95) {
        vec2 aspect = vec2(uAspect, 1.);
        vec2 home = uWordRect.xy + (aWord.xy - .5) * uWordRect.zw;
        home += wordBend(home);
        float assemble = smoothstep(seed * .09, .71 + seed * .29, uTitleIntro);
        float release = smoothstep(.015 + seed * .12, .62 + seed * .15, uStage);
        float merge = smoothstep(.41, 1., release);
        vec2 projected = screen.xy / max(screen.w, .025);
        vec2 source = rotate((projected - uWordRect.xy) * aspect, .93 * (1. - assemble) * assemble) / aspect + uWordRect.xy;
        vec2 settled = mix(source, home, assemble);
        vec2 axis = vec2(0., .075);
        vec2 whirl = rotate((settled - axis) * aspect, -release * (2.85 + seed * 1.7)) / aspect;
        vec2 infall = axis + whirl * mix(1., .12, release);
        vec2 visual = mix(infall, projected, merge);
        float share = 1. - merge;
        screen.xy = visual * screen.w;
        vTitle = share * max(assemble, release);
        signatureGlyph = step(.985, fract(seed * 439.73)) * smoothstep(.06, .25, release) * share;
        orbitGlyph *= 1. - vTitle;
        vAbsorption = mix(vAbsorption, release, vTitle);
        vBehind *= 1. - vTitle;
      }
      vGlyph = max(orbitGlyph, signatureGlyph);
    #endif
    gl_Position = screen;
    vDirection = normalize(screen.xy / max(screen.w, .025) * vec2(uAspect, 1.) + vec2(.0001));
    gl_PointSize = clamp((1.03 + .15 * horizonPresence + 1.93 * pow(seed, 7.)
      + .5 * near + .62 * vGold + 1.45 * lens + 9.5 * vStreak + .64 * vTitle
      + (12. + seed * 4.) * vGlyph) * uDpr, 1., 27.);

    vSeed = seed;
    vDepth = smoothstep(-1.8, 2., p.z);
    vPulse = lens;
    vRisk = step(.5, aMeta.y) * smoothstep(
      max(0., aMeta.y - 1.) * .21, max(0., aMeta.y - 1.) * .21 + .24, riskPhase);
    vSource = step(3.5, aMeta.y);
    vAlpha = mix(mix(flowFade, 1., graphPhase), finaleFade, finalePhase);
    vAlpha *= 1. + .18 * horizonPresence;
    float dustLight = mix(.25, .43, near);
    vAlpha *= mix(1., mix(dustLight, .69, uDive), ambient);
    vAlpha = mix(vAlpha, mix(.97, .23, titleInk()), vTitle);
    #ifdef QY_LINES
      vAlpha = mix(1. - ambient, 1., latticePhase)
        * smoothstep(.43, .91, uStage) * (1. - finalePhase) * .41;
    #endif
  }
`;

export const fragmentShader = /* glsl */ `
  ${wordmarkField}
  ${wordmarkMask}
  uniform sampler2D uAtlas;
  uniform vec2 uResolution;
  varying float vSeed;
  varying float vDepth;
  varying float vRisk;
  varying float vPulse;
  varying float vAlpha;
  varying float vSource;
  varying float vGold;
  varying float vStreak;
  varying vec2 vDirection;
  varying float vGlyph;
  varying float vSymbol;
  varying float vAbsorption;
  varying float vTitle;
  varying float vBehind;

  void main() {
    vec3 deep = vec3(.07, .48, .33);
    vec3 mint = vec3(.2078, .8510, .6275);
    vec3 color = mix(deep, mint, vDepth);
    color = mix(color, vec3(.9412, .9294, .8941), pow(vSeed, 11.) * .55 + .26 * vPulse);
    color = mix(color, vec3(.8471, .7176, .4902), vGold * .94);
    color = mix(color, vec3(.9412, .9294, .8941), vTitle * (1. - vAbsorption * .83));
    color = mix(color, mix(vec3(1., .65, .27), vec3(1., .24, .20), vSource), vRisk);
    float alpha = (.28 + .44 * vDepth + .22 * vSeed + .22 * vPulse + .12 * vGold) * vAlpha;
    #ifndef QY_LINES
      vec2 uv = gl_PointCoord - .5;
      vec2 direction = vec2(vDirection.x, -vDirection.y);
      vec2 normal = vec2(-direction.y, direction.x);
      vec2 crossSection = vec2(dot(uv, direction), dot(uv, normal) * (1. + vStreak * 6.));
      float shape = 1. - smoothstep(.12, .5, length(crossSection));
      if (vGlyph > .01) {
        vec2 letter = uv + .5;
        float shear = direction.x * (.13 + vAbsorption * .44);
        letter.x = (letter.x - .5 + uv.y * shear) / (1. + vAbsorption * .7 + vStreak) + .5;
        letter.y = (letter.y - .5) * (1.35 + vAbsorption * 1.6) + .5;
        vec2 cell = vec2(mod(vSymbol, 4.), 3. - floor(vSymbol / 4.));
        float glyphShape = 0.;
        if (all(greaterThan(letter, vec2(0.))) && all(lessThan(letter, vec2(1.)))) {
          glyphShape = texture2D(uAtlas, (cell + letter) * .25).a;
        }
        shape = mix(shape, glyphShape * (1. - .72 * vAbsorption), vGlyph);
        color = mix(color, vec3(.75, .94, .844), vGlyph * .58);
      }
      alpha *= shape;
      float covered = titleInk() * vBehind;
      if (covered > .01) alpha *= 1. - inkAt(gl_FragCoord.xy / uResolution * 2. - 1.) * covered;
      if (alpha < .015) discard;
    #endif
    gl_FragColor = vec4(color, alpha);
  }
`;
