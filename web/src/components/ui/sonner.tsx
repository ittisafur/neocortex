import { Toaster as Sonner, type ToasterProps } from "sonner";

function Toaster({ ...props }: ToasterProps) {
  return (
    <Sonner
      position="bottom-right"
      theme="dark"
      className="toaster group"
      toastOptions={{
        classNames: {
          toast:
            "group toast group-[.toaster]:border-line group-[.toaster]:bg-panel group-[.toaster]:text-ink group-[.toaster]:shadow-[0_8px_24px_rgba(0,0,0,0.45)]",
          description: "group-[.toast]:text-ink/55",
          actionButton: "group-[.toast]:bg-accent group-[.toast]:text-white",
          cancelButton: "group-[.toast]:bg-surface group-[.toast]:text-ink/70",
          success: "group-[.toaster]:border-ok/40",
          error: "group-[.toaster]:border-danger/40",
        },
      }}
      {...props}
    />
  );
}

export { Toaster };
