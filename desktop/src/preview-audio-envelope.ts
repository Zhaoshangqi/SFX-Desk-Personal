const FADE_SECONDS = .005;
const PAUSE_DELAY_MS = 12;

interface AudioRoute {
  source: MediaElementAudioSourceNode;
  gain: GainNode;
  from: number;
  to: number;
  start: number;
  end: number;
  timer?: ReturnType<typeof setTimeout>;
}

export class PreviewAudioEnvelope {
  private context: AudioContext | null = null;
  private routes = new Map<HTMLMediaElement, AudioRoute>();

  prepare(element: HTMLMediaElement): Promise<void> {
    if (typeof AudioContext === "undefined") return Promise.resolve();
    this.context ??= new AudioContext({ latencyHint: "interactive" });
    let route = this.routes.get(element);
    if (!route) {
      const gain = this.context.createGain();
      gain.gain.value = 0;
      const source = this.context.createMediaElementSource(element);
      source.connect(gain); gain.connect(this.context.destination);
      route = { source, gain, from: 0, to: 0, start: 0, end: 0 };
      this.routes.set(element, route);
    }
    this.cancelPause(route);
    this.hold(route, element.paused ? 0 : undefined);
    return this.context.state === "running" ? Promise.resolve() : this.context.resume();
  }

  fadeIn(element: HTMLMediaElement, gain = 1) {
    const route = this.routes.get(element);
    if (route && route.timer === undefined) this.ramp(route, gain);
  }

  isPausing(element: HTMLMediaElement) { return this.routes.get(element)?.timer !== undefined; }

  pause(element: HTMLMediaElement, after?: () => void) {
    const route = this.routes.get(element);
    if (!route || element.paused || this.context?.state !== "running") {
      this.stop(element); after?.(); return;
    }
    this.cancelPause(route);
    this.ramp(route, 0);
    route.timer = setTimeout(() => {
      route.timer = undefined;
      element.pause(); after?.();
    }, PAUSE_DELAY_MS);
  }

  stop(element: HTMLMediaElement) {
    const route = this.routes.get(element);
    if (route) { this.cancelPause(route); this.hold(route, 0); }
    element.pause();
  }

  dispose() {
    for (const [element, route] of this.routes) {
      this.stop(element); route.source.disconnect(); route.gain.disconnect();
    }
    this.routes.clear();
    const context = this.context; this.context = null;
    if (context && context.state !== "closed") void context.close().catch(() => {});
  }

  private cancelPause(route: AudioRoute) {
    if (route.timer !== undefined) clearTimeout(route.timer);
    route.timer = undefined;
  }

  private currentGain(route: AudioRoute) {
    const now = this.context!.currentTime;
    const fraction = route.end > route.start ? Math.max(0, Math.min(1, (now - route.start) / (route.end - route.start))) : 1;
    return route.from + (route.to - route.from) * fraction;
  }

  private hold(route: AudioRoute, value = this.currentGain(route)) {
    const now = this.context!.currentTime;
    route.gain.gain.cancelScheduledValues(now); route.gain.gain.setValueAtTime(value, now);
    route.from = value; route.to = value; route.start = now; route.end = now;
  }

  private ramp(route: AudioRoute, target: number) {
    const now = this.context!.currentTime;
    const current = this.currentGain(route);
    route.gain.gain.cancelScheduledValues(now); route.gain.gain.setValueAtTime(current, now);
    route.gain.gain.linearRampToValueAtTime(target, now + FADE_SECONDS);
    route.from = current; route.to = target; route.start = now; route.end = now + FADE_SECONDS;
  }
}
