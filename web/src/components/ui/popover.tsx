import * as React from "react";
import { Popover as PopoverPrimitive } from "radix-ui";
import { cn } from "@/lib/utils";
import { useTapGesture } from "@/components/ui/tap-open";

const Popover = PopoverPrimitive.Root;
const PopoverAnchor = PopoverPrimitive.Anchor;

const PopoverTrigger = React.forwardRef<
  React.ElementRef<typeof PopoverPrimitive.Trigger>,
  React.ComponentPropsWithoutRef<typeof PopoverPrimitive.Trigger>
>(
  (
    {
      onPointerDown,
      onPointerMove,
      onPointerUp,
      onPointerCancel,
      onClick,
      ...props
    },
    ref,
  ) => {
    const tap = useTapGesture();
    return (
      <PopoverPrimitive.Trigger
        ref={ref}
        onPointerDown={(event) => {
          tap.onPointerDown(event);
          onPointerDown?.(event);
        }}
        onPointerMove={(event) => {
          tap.onPointerMove(event);
          onPointerMove?.(event);
        }}
        onPointerUp={(event) => {
          tap.onPointerUp();
          onPointerUp?.(event);
        }}
        onPointerCancel={(event) => {
          tap.onPointerCancel();
          onPointerCancel?.(event);
        }}
        onClick={(event) => {
          if (tap.consumeDrag()) {
            event.preventDefault();
            event.stopPropagation();
            return;
          }
          onClick?.(event);
        }}
        {...props}
      />
    );
  },
);
PopoverTrigger.displayName = PopoverPrimitive.Trigger.displayName;

const PopoverContent = React.forwardRef<
  React.ElementRef<typeof PopoverPrimitive.Content>,
  React.ComponentPropsWithoutRef<typeof PopoverPrimitive.Content>
>(({ className, align = "start", sideOffset = 4, ...props }, ref) => (
  <PopoverPrimitive.Portal>
    <PopoverPrimitive.Content
      ref={ref}
      align={align}
      sideOffset={sideOffset}
      className={cn(
        "z-50 border border-line bg-panel text-ink shadow-[0_8px_24px_rgba(0,0,0,0.45)] outline-none",
        className,
      )}
      {...props}
    />
  </PopoverPrimitive.Portal>
));
PopoverContent.displayName = PopoverPrimitive.Content.displayName;

export { Popover, PopoverTrigger, PopoverAnchor, PopoverContent };
