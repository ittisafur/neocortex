/** Long names, emails, URLs, and room ids must wrap on a narrow phone. */
export const wrapText = "min-w-0 break-words wrap-anywhere";

/** Standalone links need a 40 px tap height on phones. */
export const tapLink =
  "inline-flex min-h-10 max-w-full items-center wrap-anywhere break-words";

/** Form actions stretch on phones and sit in a row from `sm` up. */
export const phoneFormActions = "flex w-full flex-col gap-2 sm:w-auto sm:flex-row sm:flex-wrap";

export const phoneFormButton = "w-full sm:w-auto";

/** Chosen select values wrap instead of clipping with an ellipsis. */
export const wrapSelectTrigger =
  "h-auto min-h-9 w-full whitespace-normal py-2 text-left *:data-[slot=select-value]:text-left *:data-[slot=select-value]:line-clamp-none *:data-[slot=select-value]:overflow-visible *:data-[slot=select-value]:whitespace-normal *:data-[slot=select-value]:wrap-anywhere";
