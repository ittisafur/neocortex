import * as React from "react";
import { Dialog as DialogPrimitive } from "radix-ui";
import { XIcon } from "lucide-react";
import { Button } from "@/components/ui/button";

const PANEL_MARK = "phoneFullscreen";

export function fieldTitle(id: string | undefined, fallback: string): string {
  if (!id || typeof document === "undefined") return fallback;
  const label = document.querySelector(`label[for="${CSS.escape(id)}"]`);
  const text = label?.textContent?.replace(/\s+/g, " ").trim();
  return text || fallback;
}

function historyRecord(): Record<string, unknown> {
  const state = history.state;
  return state && typeof state === "object" ? { ...(state as Record<string, unknown>) } : {};
}

function hasPanelMark(): boolean {
  const state = history.state;
  return Boolean(state && typeof state === "object" && (state as Record<string, unknown>)[PANEL_MARK]);
}

function pageScrollY(): number {
  const body = document.body;
  if (getComputedStyle(body).position === "fixed") {
    const top = Number.parseFloat(body.style.top || "0");
    if (!Number.isNaN(top)) return -top;
  }
  return window.scrollY || document.documentElement.scrollTop || 0;
}

/** The dimmed page behind an open panel. It stays until the tap is finished: if the
 *  panel closed on touch start, the rest of the tap would press the page behind it. */
export function PhoneDim({ onClose }: { onClose: () => void }) {
  const ref = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    const node = ref.current;
    if (!node) return;
    // Radix closes on a pointerdown that reaches the document.
    const hold = (event: Event) => event.stopPropagation();
    node.addEventListener("pointerdown", hold);
    return () => node.removeEventListener("pointerdown", hold);
  }, []);

  return (
    <div
      ref={ref}
      data-slot="phone-dim"
      aria-hidden
      className="pointer-events-auto fixed inset-0 z-50 touch-none bg-background/75"
      onClick={onClose}
    />
  );
}

export function PhoneFullscreen({
  open,
  onOpenChange,
  title,
  children,
  footer,
  returnFocusRef,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
  returnFocusRef?: React.RefObject<HTMLElement | null> | React.RefObject<HTMLButtonElement | null>;
}) {
  const onOpenChangeRef = React.useRef(onOpenChange);
  onOpenChangeRef.current = onOpenChange;
  const wasOpen = React.useRef(false);

  React.useEffect(() => {
    if (!open) return;
    if (!hasPanelMark()) {
      history.pushState({ ...historyRecord(), [PANEL_MARK]: true }, "");
    }
    const onPop = () => onOpenChangeRef.current(false);
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, [open]);

  React.useEffect(() => {
    if (open) {
      wasOpen.current = true;
      return;
    }
    if (!wasOpen.current) return;
    wasOpen.current = false;
    if (hasPanelMark()) history.back();
    returnFocusRef?.current?.focus({ preventScroll: true });
  }, [open, returnFocusRef]);

  React.useEffect(() => {
    if (!open) return;
    const body = document.body;
    const scrollY = pageScrollY();
    const prev = {
      position: body.style.position,
      top: body.style.top,
      left: body.style.left,
      right: body.style.right,
      width: body.style.width,
    };
    document.documentElement.classList.add("phone-panel-lock");
    body.style.position = "fixed";
    body.style.top = `-${scrollY}px`;
    body.style.left = "0";
    body.style.right = "0";
    body.style.width = "100%";
    return () => {
      document.documentElement.classList.remove("phone-panel-lock");
      body.style.position = prev.position;
      body.style.top = prev.top;
      body.style.left = prev.left;
      body.style.right = prev.right;
      body.style.width = prev.width;
      window.scrollTo(0, scrollY);
    };
  }, [open]);

  React.useEffect(() => {
    if (!open) return;
    const root = document.documentElement;
    const apply = () => {
      const view = window.visualViewport;
      if (!view) {
        root.style.removeProperty("--phone-vv-top");
        root.style.removeProperty("--phone-vv-height");
        return;
      }
      root.style.setProperty("--phone-vv-top", `${view.offsetTop}px`);
      root.style.setProperty("--phone-vv-height", `${view.height}px`);
    };
    apply();
    window.visualViewport?.addEventListener("resize", apply);
    window.visualViewport?.addEventListener("scroll", apply);
    return () => {
      window.visualViewport?.removeEventListener("resize", apply);
      window.visualViewport?.removeEventListener("scroll", apply);
      root.style.removeProperty("--phone-vv-top");
      root.style.removeProperty("--phone-vv-height");
    };
  }, [open]);

  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange} modal={false}>
      <DialogPrimitive.Portal>
        {open ? <PhoneDim onClose={() => onOpenChange(false)} /> : null}
        <DialogPrimitive.Content
          data-slot="phone-fullscreen"
          aria-describedby={undefined}
          onOpenAutoFocus={(event) => event.preventDefault()}
          onCloseAutoFocus={(event) => event.preventDefault()}
          className="fixed right-0 left-0 z-50 flex flex-col bg-panel text-ink outline-none"
        >
          <div className="flex shrink-0 items-center justify-between gap-2 border-b border-line px-3 py-2">
            <DialogPrimitive.Title className="min-w-0 break-words font-display text-base font-semibold">
              {title}
            </DialogPrimitive.Title>
            <DialogPrimitive.Close asChild>
              <Button type="button" variant="ghost" size="icon" aria-label="Close">
                <XIcon className="size-4" />
              </Button>
            </DialogPrimitive.Close>
          </div>
          <div className="flex min-h-0 flex-1 flex-col">{children}</div>
          {footer ? (
            <div className="shrink-0 border-t border-line bg-panel p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))]">
              {footer}
            </div>
          ) : (
            <div className="h-[env(safe-area-inset-bottom)] shrink-0" />
          )}
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}

/** Keep a phone overlay open when the browser chrome or keyboard resizes the window. */
export function useKeepOpenOnResize(enabled: boolean, open: boolean) {
  React.useEffect(() => {
    if (!enabled || !open) return;
    const stop = (event: Event) => {
      event.stopImmediatePropagation();
    };
    window.addEventListener("resize", stop, true);
    window.addEventListener("blur", stop, true);
    window.visualViewport?.addEventListener("resize", stop);
    return () => {
      window.removeEventListener("resize", stop, true);
      window.removeEventListener("blur", stop, true);
      window.visualViewport?.removeEventListener("resize", stop);
    };
  }, [enabled, open]);
}
