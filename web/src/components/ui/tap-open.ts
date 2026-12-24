import * as React from "react";

const TAP_SLOP = 10;

export function isTouchLikePointer(event: { pointerType: string }): boolean {
  return event.pointerType === "touch" || event.pointerType === "pen";
}

type Point = { x: number; y: number };

/** Tracks a finger so a drag can scroll the page without counting as a tap. */
export function useTapGesture() {
  const start = React.useRef<Point | null>(null);
  const dragged = React.useRef(false);

  const onPointerDown = (event: React.PointerEvent) => {
    if (!isTouchLikePointer(event)) {
      start.current = null;
      dragged.current = false;
      return;
    }
    start.current = { x: event.clientX, y: event.clientY };
    dragged.current = false;
  };

  const onPointerMove = (event: React.PointerEvent) => {
    if (!start.current) return;
    const dx = event.clientX - start.current.x;
    const dy = event.clientY - start.current.y;
    if (Math.hypot(dx, dy) > TAP_SLOP) dragged.current = true;
  };

  const end = () => {
    start.current = null;
  };

  const consumeDrag = () => {
    const wasDrag = dragged.current;
    dragged.current = false;
    start.current = null;
    return wasDrag;
  };

  return {
    dragged,
    onPointerDown,
    onPointerMove,
    onPointerUp: end,
    onPointerCancel: () => {
      start.current = null;
      dragged.current = false;
    },
    consumeDrag,
  };
}

export function composeTapGuard<E extends React.SyntheticEvent>(
  theirs: ((event: E) => void) | undefined,
  ours: (event: E) => void,
) {
  return (event: E) => {
    theirs?.(event);
    ours(event);
  };
}
