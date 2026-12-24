import { ApiError } from "@/lib/api";
import { demoAwareMessage } from "@/lib/demo";

export function errMessage(err: unknown): string {
  if (err instanceof ApiError) return demoAwareMessage(err.message);
  if (err instanceof Error) return demoAwareMessage(err.message);
  return demoAwareMessage(String(err));
}
