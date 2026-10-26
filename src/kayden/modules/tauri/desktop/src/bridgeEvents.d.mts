export function isBridgeEvent(event: unknown): boolean;
export function applyCaptureConfiguration<T extends { capture: boolean; captureLabel: string }>(
  config: T,
  event: { available: boolean; label: string },
): T;
