import {
  external_exports
} from "./chunk-5GWYEONG.js";

// viewer/src/generated/revisions.ts
var revisions = {
  "3.8": "8b4844bd4b193ba9e54487ed397a777993cbad56",
  "4.0": "4.0.31",
  "4.1": "4.1.56",
  "4.2": "4.2.43",
  "4.3": "4.3.13"
};
var families = ["3.8", "4.0", "4.1", "4.2", "4.3"];

// viewer/src/protocol.ts
var number = external_exports.number().finite();
var cameraSchema = external_exports.object({
  x: number.min(-1e9).max(1e9),
  y: number.min(-1e9).max(1e9),
  width: number.min(1e-9).max(1e9),
  height: number.min(1e-9).max(1e9),
  zoom: number.min(0.01).max(100)
}).strict();
var viewportSchema = external_exports.object({
  width: number.int().min(1).max(4096),
  height: number.int().min(1).max(4096),
  pixelRatio: number.min(0.25).max(3)
}).strict().refine(
  (v) => v.width * v.height * v.pixelRatio * v.pixelRatio <= 16777216,
  "Viewport exceeds 16 million pixels"
);
var debugSchema = external_exports.object({
  bones: external_exports.boolean(),
  regions: external_exports.boolean(),
  meshTriangles: external_exports.boolean(),
  meshHull: external_exports.boolean(),
  clipping: external_exports.boolean(),
  boundingBoxes: external_exports.boolean(),
  paths: external_exports.boolean(),
  origin: external_exports.boolean(),
  bounds: external_exports.boolean()
}).strict();
var backgroundSchema = external_exports.object({
  rgba: external_exports.tuple([
    number.min(0).max(1),
    number.min(0).max(1),
    number.min(0).max(1),
    number.min(0).max(1)
  ])
}).strict();
var empty = external_exports.object({}).strict();
var variant = (command, payload) => external_exports.object({
  protocolVersion: external_exports.literal(1),
  sessionId: external_exports.string().min(1).max(128),
  requestId: external_exports.string().min(1).max(128),
  command: external_exports.literal(command),
  payload
}).strict();
var requestSchema = external_exports.discriminatedUnion("command", [
  variant("PLAY", empty),
  variant("PAUSE", empty),
  variant("RESUME", empty),
  variant("STOP", empty),
  variant("CAPTURE_POSE", empty),
  variant("CAPTURE_FRAME", empty),
  variant("DISPOSE", empty),
  variant("GET_RUNTIME_INFO", empty),
  variant("RESET_CAMERA", empty),
  variant("SEEK", external_exports.object({ seconds: number.min(0).max(600) }).strict()),
  variant("STEP", external_exports.object({ seconds: number.min(0).max(1) }).strict()),
  variant(
    "SET_ANIMATION",
    external_exports.object({ name: external_exports.string().min(1).max(1024), mix: number.min(0).max(10) }).strict()
  ),
  variant(
    "SET_SKIN",
    external_exports.object({ name: external_exports.string().max(1024).nullable() }).strict()
  ),
  variant("SET_SPEED", external_exports.object({ scale: number.min(0).max(4) }).strict()),
  variant("SET_LOOP", external_exports.object({ enabled: external_exports.boolean() }).strict()),
  variant("SET_DEBUG", debugSchema),
  variant("SET_CAMERA", cameraSchema),
  variant("SET_VIEWPORT", viewportSchema.nullable()),
  variant("SET_BACKGROUND", backgroundSchema)
]);
var hash = external_exports.string().regex(/^[a-f0-9]{64}$/);
var assetsSchema = external_exports.object({
  sessionId: external_exports.string().min(1).max(128),
  assetId: external_exports.string(),
  family: external_exports.enum(families),
  exportVersion: external_exports.string(),
  runtimeRevision: external_exports.string(),
  skeleton: external_exports.string(),
  atlas: external_exports.string(),
  pages: external_exports.record(
    external_exports.string(),
    external_exports.object({
      url: external_exports.string(),
      sha256: hash,
      width: number.int().positive().max(8192),
      height: number.int().positive().max(8192),
      pma: external_exports.boolean()
    }).strict()
  ),
  binary: external_exports.boolean(),
  sourceRisk: external_exports.boolean(),
  checksums: external_exports.record(external_exports.string(), hash),
  resourceHashes: external_exports.record(external_exports.string(), hash),
  conversionQualification: external_exports.literal("UNCHANGED_NOT_INFERRED_FROM_PLAYBACK")
}).strict();

export {
  revisions,
  cameraSchema,
  viewportSchema,
  debugSchema,
  backgroundSchema,
  requestSchema,
  assetsSchema
};
//# sourceMappingURL=chunk-WW22T4CN.js.map
