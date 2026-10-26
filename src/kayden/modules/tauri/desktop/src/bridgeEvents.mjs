// Validate the wire fields consumed by the desktop client. Protocol meaning
// remains with the Python presentation module; this is a client-side guard.
export function isBridgeEvent(event) {
  if (!event || typeof event !== "object" || typeof event.type !== "string") return false;
  switch (event.type) {
    case "user":
    case "status":
      return typeof event.message === "string";
    case "assistant":
    case "draft":
      return typeof event.text === "string";
    case "finish":
      return typeof event.interrupted === "boolean";
    case "capture_state":
      return ["idle", "recording", "transcribing"].includes(event.state);
    case "capture_config":
      return typeof event.available === "boolean" && typeof event.label === "string";
    case "model":
      return typeof event.model === "string";
    case "controls":
      return Array.isArray(event.controls) && event.controls.every((control) =>
        control !== null && typeof control === "object"
        && typeof control.id === "string" && typeof control.label === "string"
        && ["button", "toggle", "selection"].includes(control.kind)
        && typeof control.enabled === "boolean"
        && ["header", "composer", "menu"].includes(control.placement)
        && Array.isArray(control.options));
    case "permission":
      return typeof event.requestId === "string"
        && typeof event.operationId === "string"
        && typeof event.label === "string"
        && event.arguments !== null
        && typeof event.arguments === "object"
        && !Array.isArray(event.arguments)
        && Array.isArray(event.effects)
        && typeof event.origin === "string";
    default:
      return false;
  }
}

export function applyCaptureConfiguration(config, event) {
  return { ...config, capture: event.available, captureLabel: event.label };
}
