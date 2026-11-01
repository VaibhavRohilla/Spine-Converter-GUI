import {
  assetsSchema,
  backgroundSchema,
  cameraSchema,
  debugSchema,
  requestSchema,
  revisions,
  viewportSchema
} from "./chunk-WW22T4CN.js";
import {
  sha256
} from "./chunk-KSMY2OZ5.js";
import {
  ViewerError,
  cancelled,
  diagnostic
} from "./chunk-5GWYEONG.js";

// viewer/src/bridge.ts
function createHostBridge(viewer) {
  const replies = [];
  const events = [];
  const requests = /* @__PURE__ */ new Set();
  viewer.subscribe((event) => {
    events.push(event);
    if (events.length > 256) events.shift();
  });
  return {
    submit(serialized) {
      if (serialized.length > 16384 || replies.length >= 16 || requests.size >= 16)
        return false;
      let parsed;
      try {
        parsed = requestSchema.safeParse(JSON.parse(serialized));
      } catch {
        return false;
      }
      if (!parsed.success || parsed.data.sessionId !== viewer.sessionId || requests.has(parsed.data.requestId))
        return false;
      requests.add(parsed.data.requestId);
      void viewer.request(parsed.data).then((reply) => {
        replies.push(reply);
      });
      return true;
    },
    takeReplies() {
      const result = JSON.stringify(replies);
      for (const reply of replies) requests.delete(reply.requestId);
      replies.length = 0;
      return result;
    },
    takeEvents() {
      const result = JSON.stringify(
        events.map(([event, detail]) => ({ event, detail }))
      );
      events.length = 0;
      return result;
    }
  };
}

// viewer/src/generated/factories.ts
var factories = {
  "3.8": () => import("./kernel38-X6BT4IZH.js"),
  "4.0": () => import("./kernel40-TOIOUESG.js"),
  "4.1": () => import("./kernel41-OYOW4D5H.js"),
  "4.2": () => import("./kernel42-UP4KBX54.js"),
  "4.3": () => import("./kernel43-77AOU623.js")
};

// viewer/src/clock.ts
var FIXED_STEP = 1 / 60;
function simulationSteps(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0 || seconds > 600)
    throw new ViewerError(
      "VIEWER_RESOURCE_LIMIT_EXCEEDED",
      "Simulation time must be between 0 and 600 seconds."
    );
  const whole = Math.floor(seconds / FIXED_STEP);
  const remainder = seconds - whole * FIXED_STEP;
  return { whole, remainder: remainder > 1e-10 ? remainder : 0 };
}
var RealtimeClock = class {
  previous = null;
  reset() {
    this.previous = null;
  }
  delta(now) {
    if (!Number.isFinite(now))
      throw new ViewerError("RUNTIME_UPDATE_FAILED", "Non-finite clock");
    const delta = this.previous === null ? 0 : Math.min(Math.max((now - this.previous) / 1e3, 0), 0.05);
    this.previous = now;
    return delta;
  }
};

// viewer/src/viewer.ts
var flow = {
  CREATED: ["LOADING_RUNTIME"],
  LOADING_RUNTIME: ["LOADING_ASSETS"],
  LOADING_ASSETS: ["INITIALIZING"],
  INITIALIZING: ["READY"],
  READY: ["PLAYING", "PAUSED", "STOPPED", "SEEKING"],
  PLAYING: ["PAUSED", "STOPPED", "SEEKING"],
  PAUSED: ["PLAYING", "STOPPED", "SEEKING"],
  STOPPED: ["PLAYING", "PAUSED", "SEEKING"],
  SEEKING: ["PAUSED"],
  FAILED: ["LOADING_RUNTIME"],
  DISPOSING: ["DISPOSED"],
  DISPOSED: []
};
var cleanDebug = () => ({
  bones: false,
  regions: false,
  meshTriangles: false,
  meshHull: false,
  clipping: false,
  boundingBoxes: false,
  paths: false,
  origin: false,
  bounds: false
});
var SpineViewer = class extends EventTarget {
  constructor(canvas, assets, sessionId) {
    super();
    this.canvas = canvas;
    this.sessionId = sessionId;
    this.assets = assetsSchema.parse(assets);
    if (sessionId !== this.assets.sessionId)
      throw new ViewerError("INVALID_PROTOCOL_REQUEST");
    this.resize = new ResizeObserver(() => {
      if (this.kernel && this.isUsable()) {
        try {
          this.render();
        } catch (e) {
          this.fail(
            e instanceof Error ? e : new Error("Non-Error runtime exception", { cause: e })
          );
        }
      }
    });
    this.resize.observe(canvas);
    canvas.addEventListener("webglcontextlost", this.lost);
    canvas.addEventListener("webglcontextrestored", this.restored);
    document.addEventListener("visibilitychange", this.visibility);
  }
  canvas;
  sessionId;
  currentState = "CREATED";
  kernel = null;
  abort = new AbortController();
  frame = 0;
  clock = new RealtimeClock();
  epoch = 0;
  animation = null;
  skin = null;
  time = 0;
  loop = true;
  speed = 1;
  debug = cleanDebug();
  camera = { x: 0, y: 0, width: 100, height: 100, zoom: 1 };
  effectiveCamera = { ...this.camera };
  baseBounds = { x: 0, y: 0, width: 100, height: 100 };
  background = [0, 0, 0, 0];
  viewport = null;
  resize;
  clockPolicy = "setup";
  capturing = false;
  lastTimeEvent = 0;
  assets;
  get state() {
    return this.currentState;
  }
  lost = (e) => {
    e.preventDefault();
    this.fail(
      new ViewerError(
        "WEBGL_CONTEXT_LOST",
        "Graphics context lost. Resources were disposed. Retry after restoration or create a new view."
      )
    );
  };
  restored = () => this.notify("RUNTIME_WARNING", {
    ...diagnostic(
      new ViewerError(
        "WEBGL_CONTEXT_LOST",
        "Context restored. Explicit load() retry is required; no stale playback is resumed."
      ),
      this.assets
    ),
    severity: "warning"
  });
  visibility = () => this.clock.reset();
  eventListeners = /* @__PURE__ */ new Set();
  subscribe(listener) {
    if (this.state === "DISPOSED")
      throw new ViewerError("INVALID_SESSION_STATE");
    this.eventListeners.add(listener);
    return () => {
      this.eventListeners.delete(listener);
    };
  }
  notify(...event) {
    const [type, detail] = event;
    this.dispatchEvent(new CustomEvent(type, { detail }));
    for (const listener of this.eventListeners) {
      try {
        listener(event);
      } catch (error) {
        reportError(error);
      }
    }
  }
  transition(state) {
    if (state === this.currentState) return;
    const terminal = this.state === "DISPOSED" || this.state === "DISPOSING";
    if (!flow[this.state].includes(state) && !(state === "DISPOSING" && !terminal) && !(state === "FAILED" && !terminal))
      throw new ViewerError(
        "INVALID_SESSION_STATE",
        `Illegal transition ${this.state} -> ${state}`
      );
    this.currentState = state;
    this.notify("PLAYBACK_CHANGED", { state, sessionId: this.sessionId });
  }
  fail(error) {
    if (this.state === "DISPOSED" || this.state === "DISPOSING") return;
    this.abort.abort();
    this.epoch++;
    cancelAnimationFrame(this.frame);
    this.clock.reset();
    this.kernel?.dispose();
    this.kernel = null;
    this.transition("FAILED");
    this.notify("RUNTIME_ERROR", diagnostic(error, this.assets));
  }
  async load() {
    if (this.state !== "CREATED" && this.state !== "FAILED")
      throw new ViewerError("INVALID_SESSION_STATE");
    this.abort = new AbortController();
    const epoch = ++this.epoch;
    this.time = 0;
    this.animation = null;
    this.skin = null;
    this.clockPolicy = "setup";
    try {
      if (this.assets.exportVersion.split(".").slice(0, 2).join(".") !== this.assets.family || this.assets.runtimeRevision !== revisions[this.assets.family])
        throw new ViewerError("RUNTIME_VERSION_MISMATCH");
      if (this.assets.sourceRisk)
        this.notify("RUNTIME_WARNING", {
          ...diagnostic(
            new ViewerError(
              "SOURCE_EXPORT_KNOWN_BUG",
              "Original 3.8.75 playback is not established. Source metadata is preserved."
            ),
            this.assets
          ),
          severity: "warning"
        });
      this.transition("LOADING_RUNTIME");
      this.notify("LOAD_STARTED", { sessionId: this.sessionId });
      const module = await factories[this.assets.family]();
      cancelled(this.abort.signal);
      this.notify("RUNTIME_READY", {
        family: this.assets.family,
        revision: this.assets.runtimeRevision
      });
      this.transition("LOADING_ASSETS");
      const kernel = await module.createKernel(
        this.canvas,
        this.assets,
        this.abort.signal
      );
      if (this.abort.signal.aborted || epoch !== this.epoch) {
        kernel.dispose();
        throw new ViewerError("VIEWER_SESSION_CANCELLED");
      }
      this.kernel = kernel;
      this.notify("ASSETS_LOADED", { pages: Object.keys(this.assets.pages) });
      this.transition("INITIALIZING");
      this.baseBounds = kernel.bounds();
      this.fit();
      this.render();
      this.transition("READY");
      this.notify("VIEWER_READY", this.info());
    } catch (e) {
      if (epoch === this.epoch)
        this.fail(
          e instanceof Error ? e : new Error("Non-Error runtime exception", { cause: e })
        );
      throw e;
    }
  }
  isUsable() {
    return ["READY", "PLAYING", "PAUSED", "STOPPED"].includes(this.state);
  }
  ready() {
    if (!this.kernel || !this.isUsable())
      throw new ViewerError(
        "INVALID_SESSION_STATE",
        `Viewer is ${this.state}.`
      );
    return this.kernel;
  }
  duration() {
    return this.kernel?.animations.find((a) => a.name === this.animation)?.duration ?? 0;
  }
  info() {
    return {
      state: this.state,
      family: this.assets.family,
      revision: this.assets.runtimeRevision,
      exportVersion: this.assets.exportVersion,
      animations: this.kernel?.animations ?? [],
      skins: this.kernel?.skins ?? [],
      animation: this.animation,
      time: this.time,
      animationTime: this.displayTime(),
      duration: this.duration(),
      progress: this.duration() ? this.displayTime() / this.duration() : 0,
      loop: this.loop,
      speed: this.speed,
      camera: { ...this.camera },
      statistics: this.kernel ? { ...this.kernel.statistics } : null,
      limitations: [
        "single animation track control",
        "seek discards mixing history",
        "deterministic results scoped to runtime, fixture and fixed-step policy",
        "GPU timing and heap ownership not inferred from frame timing"
      ]
    };
  }
  displayTime() {
    const d = this.duration();
    return d ? this.loop ? this.time % d : Math.min(d, this.time) : 0;
  }
  advance(delta, events) {
    const k = this.ready();
    if (!this.animation) throw new ViewerError("ANIMATION_NOT_FOUND");
    const bounded = this.loop ? delta : Math.max(0, Math.min(delta, this.duration() - this.time));
    for (const event of k.advance(bounded, events))
      this.notify("ANIMATION_EVENT", event);
    this.time += bounded;
    if (!this.loop && this.time >= this.duration() && this.state === "PLAYING") {
      this.pause();
      this.notify("ANIMATION_COMPLETE", {
        animation: this.animation,
        time: this.time
      });
    }
  }
  tick = (now) => {
    if (this.state !== "PLAYING") return;
    try {
      const delta = this.clock.delta(now);
      this.advance(delta * this.speed, true);
      this.clockPolicy = "realtime";
      this.render();
      if (now - this.lastTimeEvent > 100) {
        this.lastTimeEvent = now;
        this.notify("TIME_CHANGED", {
          time: this.time,
          animationTime: this.displayTime()
        });
      }
      if (this.state === "PLAYING")
        this.frame = requestAnimationFrame(this.tick);
    } catch (e) {
      this.fail(
        e instanceof Error ? e : new Error("Non-Error runtime exception", { cause: e })
      );
    }
  };
  async play() {
    const k = this.ready();
    if (this.state === "PLAYING") return;
    if (!this.animation) {
      const first = k.animations.find((a) => a.duration > 0) ?? k.animations[0];
      if (!first) throw new ViewerError("ANIMATION_NOT_FOUND");
      this.setAnimation(first.name, 0);
    }
    if (!this.loop && this.time >= this.duration()) await this.seek(0);
    this.ready();
    this.transition("PLAYING");
    this.clock.reset();
    this.frame = requestAnimationFrame(this.tick);
  }
  pause() {
    this.ready();
    cancelAnimationFrame(this.frame);
    this.clock.reset();
    if (this.state === "PLAYING") this.transition("PAUSED");
  }
  stop() {
    const k = this.ready();
    cancelAnimationFrame(this.frame);
    this.clock.reset();
    k.reset(this.skin);
    this.time = 0;
    this.animation = null;
    this.clockPolicy = "setup";
    this.transition("STOPPED");
    this.render();
  }
  setAnimation(name, mix) {
    const k = this.ready();
    if (!Number.isFinite(mix) || mix < 0 || mix > 10)
      throw new ViewerError("INVALID_PROTOCOL_REQUEST");
    if (!k.animations.some((a) => a.name === name))
      throw new ViewerError(
        "ANIMATION_NOT_FOUND",
        `No animation named ${name}.`
      );
    if (mix === 0) k.reset(this.skin);
    k.animate(name, this.loop, mix);
    this.animation = name;
    this.time = 0;
    this.clock.reset();
    this.clockPolicy = "fixed-1/60";
    k.advance(0, false);
    this.render();
  }
  async seek(seconds) {
    const k = this.ready();
    if (!this.animation) throw new ViewerError("ANIMATION_NOT_FOUND");
    simulationSteps(seconds);
    const target = this.loop ? seconds : Math.min(seconds, this.duration());
    const steps = simulationSteps(target);
    this.pause();
    this.transition("SEEKING");
    const epoch = this.epoch;
    try {
      k.reset(this.skin);
      k.animate(this.animation, this.loop, 0);
      k.advance(0, false);
      for (let i = 0; i < steps.whole; i++) {
        k.advance(FIXED_STEP, false);
        if (i % 120 === 119) {
          await new Promise((resolve) => setTimeout(resolve, 0));
          cancelled(this.abort.signal);
          if (epoch !== this.epoch)
            throw new ViewerError("VIEWER_SESSION_CANCELLED");
        }
      }
      if (steps.remainder) k.advance(steps.remainder, false);
      cancelled(this.abort.signal);
      this.time = target;
      this.clock.reset();
      this.clockPolicy = "fixed-1/60";
      this.transition("PAUSED");
      this.render();
    } catch (e) {
      if (epoch === this.epoch)
        this.fail(
          e instanceof Error ? e : new Error("Non-Error runtime exception", { cause: e })
        );
      throw e;
    }
  }
  step(seconds) {
    if (!Number.isFinite(seconds) || seconds < 0 || seconds > 1)
      throw new ViewerError("INVALID_PROTOCOL_REQUEST");
    this.pause();
    const steps = simulationSteps(seconds);
    for (let i = 0; i < steps.whole; i++) this.advance(FIXED_STEP, false);
    if (steps.remainder) this.advance(steps.remainder, false);
    this.clockPolicy = "fixed-1/60";
    this.render();
  }
  async setSkin(name) {
    const k = this.ready();
    if (name !== null && !k.skins.includes(name))
      throw new ViewerError("SKIN_NOT_FOUND", `No skin named ${name}.`);
    this.pause();
    this.skin = name;
    k.reset(name);
    if (this.animation) await this.seek(this.time);
    else this.render();
  }
  fit() {
    const b = this.baseBounds;
    this.camera = {
      x: b.x + b.width / 2,
      y: b.y + b.height / 2,
      width: Math.max(1, b.width) * 1.15,
      height: Math.max(1, b.height) * 1.15,
      zoom: 1
    };
  }
  resetCamera() {
    this.ready();
    this.fit();
    this.render();
  }
  setCamera(camera) {
    this.ready();
    this.camera = cameraSchema.parse(camera);
    this.render();
  }
  setViewport(viewport) {
    this.ready();
    this.viewport = viewport === null ? null : viewportSchema.parse(viewport);
    this.render();
  }
  setDebug(debug) {
    this.ready();
    this.debug = debugSchema.parse(debug);
    this.render();
  }
  setBackground(rgba) {
    this.ready();
    this.background = backgroundSchema.parse({ rgba }).rgba;
    this.render();
  }
  render() {
    const k = this.kernel;
    if (!k) return;
    const dpr = this.viewport?.pixelRatio ?? Math.min(devicePixelRatio, 3);
    const w = Math.max(
      1,
      Math.round((this.viewport?.width ?? this.canvas.clientWidth) * dpr)
    );
    const h = Math.max(
      1,
      Math.round((this.viewport?.height ?? this.canvas.clientHeight) * dpr)
    );
    if (w * h > 16777216 || w > 8192 || h > 8192)
      throw new ViewerError(
        "VIEWER_RESOURCE_LIMIT_EXCEEDED",
        "Canvas exceeds capture limits."
      );
    if (this.canvas.width !== w || this.canvas.height !== h) {
      this.canvas.width = w;
      this.canvas.height = h;
    }
    const c = { ...this.camera };
    const aspect = w / h;
    if (c.width / c.height < aspect) c.width = c.height * aspect;
    else c.height = c.width / aspect;
    this.effectiveCamera = c;
    k.render(c, this.background, this.debug);
  }
  capturePose() {
    return {
      ...this.ready().pose(),
      runtime: `${this.assets.family}@${this.assets.runtimeRevision}`,
      exportVersion: this.assets.exportVersion,
      animation: this.animation,
      time: this.time,
      clock: this.clockPolicy,
      eventsDuringSeek: "suppressed"
    };
  }
  async captureFrame() {
    this.ready();
    if (this.capturing)
      throw new ViewerError(
        "INVALID_SESSION_STATE",
        "A capture is already pending."
      );
    this.capturing = true;
    const epoch = this.epoch;
    try {
      this.pause();
      this.render();
      const pose = this.capturePose();
      const png = this.canvas.toDataURL("image/png");
      if (!png.startsWith("data:image/png;base64,"))
        throw new ViewerError("FRAME_CAPTURE_FAILED");
      const metadata = {
        width: this.canvas.width,
        height: this.canvas.height,
        dpr: this.viewport?.pixelRatio ?? Math.min(devicePixelRatio, 3),
        camera: { ...this.effectiveCamera },
        background: [...this.background],
        pma: this.kernel?.pma ?? false,
        debug: { ...this.debug },
        pose,
        colorSpace: "srgb",
        antialias: false
      };
      const bytes = Uint8Array.from(
        atob(png.split(",")[1] ?? ""),
        (c) => c.charCodeAt(0)
      );
      const digest = await sha256(bytes);
      cancelled(this.abort.signal);
      if (epoch !== this.epoch)
        throw new ViewerError("VIEWER_SESSION_CANCELLED");
      const result = { png, sha256: digest, ...metadata };
      this.notify("FRAME_CAPTURED", { ...metadata, sha256: digest });
      return result;
    } catch (e) {
      if (e instanceof ViewerError) throw e;
      throw new ViewerError("FRAME_CAPTURE_FAILED", String(e));
    } finally {
      this.capturing = false;
    }
  }
  dispose() {
    if (this.state === "DISPOSED") return;
    this.transition("DISPOSING");
    this.epoch++;
    this.abort.abort();
    cancelAnimationFrame(this.frame);
    this.resize.disconnect();
    this.canvas.removeEventListener("webglcontextlost", this.lost);
    this.canvas.removeEventListener("webglcontextrestored", this.restored);
    document.removeEventListener("visibilitychange", this.visibility);
    this.kernel?.dispose();
    this.kernel = null;
    this.transition("DISPOSED");
    this.notify("SESSION_DISPOSED", { sessionId: this.sessionId });
    this.eventListeners.clear();
  }
  async request(input) {
    const parsed = requestSchema.safeParse(input);
    const base = {
      protocolVersion: 1,
      sessionId: this.sessionId,
      requestId: input?.requestId ?? "invalid"
    };
    try {
      if (!parsed.success || parsed.data.sessionId !== this.sessionId)
        throw new ViewerError(
          "INVALID_PROTOCOL_REQUEST",
          parsed.success ? "Session ID differs." : parsed.error.message
        );
      if (this.capturing && !["DISPOSE", "GET_RUNTIME_INFO"].includes(parsed.data.command))
        throw new ViewerError("INVALID_SESSION_STATE", "Capture is pending.");
      const result = await this.execute(parsed.data);
      this.notify("VIEWER_UPDATED", this.info());
      return { ...base, success: true, result, diagnostics: [] };
    } catch (e) {
      const d = diagnostic(
        e instanceof Error ? e : new Error("Non-Error runtime exception", { cause: e }),
        this.assets
      );
      return { ...base, success: false, result: null, diagnostics: [d] };
    }
  }
  async execute(r) {
    switch (r.command) {
      case "PLAY":
      case "RESUME":
        await this.play();
        break;
      case "PAUSE":
        this.pause();
        break;
      case "STOP":
        this.stop();
        break;
      case "SEEK":
        await this.seek(r.payload.seconds);
        break;
      case "STEP":
        this.step(r.payload.seconds);
        break;
      case "SET_ANIMATION":
        this.setAnimation(r.payload.name, r.payload.mix);
        break;
      case "SET_SKIN":
        await this.setSkin(r.payload.name);
        break;
      case "SET_SPEED":
        this.ready();
        this.speed = r.payload.scale;
        break;
      case "SET_LOOP":
        this.ready();
        this.loop = r.payload.enabled;
        if (this.animation) await this.seek(this.time);
        break;
      case "SET_DEBUG":
        this.setDebug(r.payload);
        break;
      case "SET_CAMERA":
        this.setCamera(r.payload);
        break;
      case "RESET_CAMERA":
        this.resetCamera();
        break;
      case "SET_VIEWPORT":
        this.setViewport(r.payload);
        break;
      case "SET_BACKGROUND":
        this.setBackground(r.payload.rgba);
        break;
      case "CAPTURE_POSE":
        return this.capturePose();
      case "CAPTURE_FRAME":
        return await this.captureFrame();
      case "GET_RUNTIME_INFO":
        return this.info();
      case "DISPOSE":
        this.dispose();
        break;
    }
    return null;
  }
};

export {
  createHostBridge,
  cleanDebug,
  SpineViewer
};
//# sourceMappingURL=chunk-7YGNOL7M.js.map
