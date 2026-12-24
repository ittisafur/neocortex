export const DEMO_UNAVAILABLE = "Not available in demo accounts";

export function isDemoRole(role: string | undefined): boolean {
  return role === "demo";
}

export function demoAwareMessage(message: string): string {
  return message === "demo_read_only" ? DEMO_UNAVAILABLE : message;
}
