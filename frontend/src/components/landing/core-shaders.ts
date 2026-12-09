export const vertexShader = /* glsl */ `
  attribute vec3 aGraph;
  attribute vec3 aLattice;
  attribute vec3 aFinale;
  attribute vec3 aMeta;
  uniform float uStage;
  uniform float uDive;
  uniform float uTime;
  uniform float uDpr;
  uniform float uAspect;
  uniform vec2 uPointer;
  uniform float uForce;
  varying float vSeed;
  varying float vDepth;
  varying float vRisk;
  varying float vPulse;
  varying float vAlpha;
  varying float vSource;
  varying float vGold;
  varying float vStreak;
  varying vec2 vDirection;

  vec3 horizon(vec3 orbit, float seed, out float fade, out float gold) {
    float stream = fract(orbit.y - uTime * (.034 + .021 * seed) + 1.);
    float radius = 1.12 + 2.62 * pow(stream, 1.41);
    float phase = orbit.x + uTime * (.31 * pow(radius, -1.5) + .055) + 1.4 / (radius + .35);
    vec2 orbitDirection = vec2(cos(phase), sin(phase));
    float rear = smoothstep(.01, .98, orbitDirection.y);
    float fold = rear * (.78 + .65 * (1. - stream)) * (.5 + .5 * seed);
    vec2 plane = vec2(radius * orbitDirection.x,
      radius * orbitDirection.y * .45 + fold + orbit.z * (.13 + stream * .22));

    // This radial remapping keeps a shadow while bending the visible sheet around it.
    float distance = length(plane);
    float curved = sqrt(dot(plane, plane) + 1.74 * exp(-.40 * dot(plane, plane)));
    plane *= curved / max(distance, .12);
    plane = mat2(.980, .199, -.199, .980) * plane;

    fade = smoothstep(.015, .105, stream) * (1. - smoothstep(.89, 1., stream))
      * smoothstep(.10, .28, distance) * (1. - .46 * stream);
    float rimDistance = (curved - 1.47) * 5.6;
    float rim = exp(-rimDistance * rimDistance);
    gold = rim * smoothstep(.19, .99, cos(phase - .90)) * smoothstep(.49, .94, seed);
    return vec3(plane, orbitDirection.y * radius * .32 + orbit.z * .24);
  }

  void main() {
    float graphPhase = smoothstep(.23, .98, uStage);
    float latticePhase = smoothstep(2., 3., uStage);
    float finalePhase = smoothstep(3., 4., uStage);
    float riskPhase = smoothstep(1.04, 1.92, uStage) * (1. - latticePhase);
    float seed = aMeta.x;
    float ambient = aMeta.z;
    float foldLight = 0.;
    float finaleLight = 0.;
    float flowFade = 1.;
    float finaleFade = 1.;
    vec3 start = position;
    vec3 end = aFinale;
    #ifndef QY_LINES
      if (ambient < .5 && uStage < .98) start = horizon(position, seed, flowFade, foldLight);
      if (ambient < .5 && uStage > 3.) end = horizon(aFinale, seed, finaleFade, finaleLight) * vec3(.87, .88, .84);
    #endif
    vec3 p = mix(start, aGraph, graphPhase);
    p = mix(p, aLattice, latticePhase);
    p = mix(p, end, finalePhase);
    float transition = sin(fract(uStage) * 3.14159);
    p.z += transition * (.4 + .45 * seed) * sin(seed * 62.8 + uTime * 1.15);
    p.y += mix(.25, .06, graphPhase) * (1. - finalePhase);
    p.z += uDive * (.36 + .61 * seed);
    float small = 1. - smoothstep(.5, .82, uAspect);
    p.xy *= 1. - .20 * small * graphPhase * (1. - finalePhase);
    p.y += .38 * small * graphPhase * (1. - finalePhase);

    vec4 screen = projectionMatrix * modelViewMatrix * vec4(p, 1.);
    vec2 projected = screen.xy / max(screen.w, .025);
    vDirection = normalize(projected * vec2(uAspect, 1.) + vec2(.0001));
    vStreak = uDive * (.43 + seed * .57);
    screen.xy *= 1. + vStreak * (.27 + .29 * (1. - graphPhase));

    vec2 delta = screen.xy / max(screen.w, .025) - uPointer;
    vec2 aspectDelta = vec2(delta.x * uAspect, delta.y);
    float lens = exp(-dot(aspectDelta, aspectDelta) * 7.5) * uForce;
    screen.xy += (delta * .42 + vec2(0., .09 * sin(p.x * 4. + uTime * 3.))) * lens * screen.w;
    gl_Position = screen;
    gl_PointSize = clamp((1.03 + 1.93 * pow(seed, 7.) + 1.45 * lens + 9.5 * vStreak) * uDpr, 1., 17.);

    vSeed = seed;
    vDepth = smoothstep(-1.8, 2., p.z);
    vPulse = lens;
    vRisk = step(.5, aMeta.y) * smoothstep(
      max(0., aMeta.y - 1.) * .21, max(0., aMeta.y - 1.) * .21 + .24, riskPhase);
    vSource = step(3.5, aMeta.y);
    vGold = foldLight * (1. - graphPhase) + .72 * finaleLight * finalePhase;
    vAlpha = mix(mix(flowFade, 1., graphPhase), finaleFade, finalePhase);
    vAlpha *= mix(1., mix(.14, .32, graphPhase * (1. - finalePhase)), ambient);
    #ifdef QY_LINES
      vAlpha = mix(1. - ambient, 1., latticePhase)
        * smoothstep(.43, .91, uStage) * (1. - finalePhase) * .41;
    #endif
  }
`;

export const fragmentShader = /* glsl */ `
  varying float vSeed;
  varying float vDepth;
  varying float vRisk;
  varying float vPulse;
  varying float vAlpha;
  varying float vSource;
  varying float vGold;
  varying float vStreak;
  varying vec2 vDirection;

  void main() {
    vec3 deep = vec3(.07, .48, .33);
    vec3 mint = vec3(.2078, .8510, .6275);
    vec3 color = mix(deep, mint, vDepth);
    color = mix(color, vec3(.9412, .9294, .8941), pow(vSeed, 11.) * .55 + .26 * vPulse);
    color = mix(color, vec3(.8471, .7176, .4902), vGold * .86);
    color = mix(color, mix(vec3(1., .65, .27), vec3(1., .24, .20), vSource), vRisk);
    float alpha = (.28 + .44 * vDepth + .22 * vSeed + .22 * vPulse) * vAlpha;
    #ifndef QY_LINES
      vec2 uv = gl_PointCoord - .5;
      vec2 direction = vec2(vDirection.x, -vDirection.y);
      vec2 normal = vec2(-direction.y, direction.x);
      vec2 crossSection = vec2(dot(uv, direction), dot(uv, normal) * (1. + vStreak * 6.));
      alpha *= 1. - smoothstep(.12, .5, length(crossSection));
      if (alpha < .015) discard;
    #endif
    gl_FragColor = vec4(color, alpha);
  }
`;
