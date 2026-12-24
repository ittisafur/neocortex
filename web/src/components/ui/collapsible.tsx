import * as React from "react"
import { Collapsible as CollapsiblePrimitive } from "radix-ui"
import { useTapGesture } from "@/components/ui/tap-open"

function Collapsible({
  ...props
}: React.ComponentProps<typeof CollapsiblePrimitive.Root>) {
  return <CollapsiblePrimitive.Root data-slot="collapsible" {...props} />
}

function CollapsibleTrigger({
  onPointerDown,
  onPointerMove,
  onPointerUp,
  onPointerCancel,
  onClick,
  ...props
}: React.ComponentProps<typeof CollapsiblePrimitive.CollapsibleTrigger>) {
  const tap = useTapGesture()
  return (
    <CollapsiblePrimitive.CollapsibleTrigger
      data-slot="collapsible-trigger"
      onPointerDown={(event) => {
        tap.onPointerDown(event)
        onPointerDown?.(event)
      }}
      onPointerMove={(event) => {
        tap.onPointerMove(event)
        onPointerMove?.(event)
      }}
      onPointerUp={(event) => {
        tap.onPointerUp()
        onPointerUp?.(event)
      }}
      onPointerCancel={(event) => {
        tap.onPointerCancel()
        onPointerCancel?.(event)
      }}
      onClick={(event) => {
        if (tap.consumeDrag()) {
          event.preventDefault()
          event.stopPropagation()
          return
        }
        onClick?.(event)
      }}
      {...props}
    />
  )
}

function CollapsibleContent({
  ...props
}: React.ComponentProps<typeof CollapsiblePrimitive.CollapsibleContent>) {
  return (
    <CollapsiblePrimitive.CollapsibleContent
      data-slot="collapsible-content"
      {...props}
    />
  )
}

export { Collapsible, CollapsibleTrigger, CollapsibleContent }
