import { wrapText } from "@/features/phone/wrap";

type PageHeaderProps = {
  eyebrow: string;
  title: string;
  description?: string;
};

export function PageHeader({ eyebrow, title, description }: PageHeaderProps) {
  return (
    <header className="reveal mb-6 min-w-0">
      <p className="text-[0.7rem] font-semibold uppercase tracking-[0.14em] text-accent">
        {eyebrow}
      </p>
      <h1 className={`font-display mt-1 text-2xl font-semibold tracking-tight text-foreground sm:text-3xl ${wrapText}`}>
        {title}
      </h1>
      {description ? (
        <p className={`mt-2 max-w-2xl text-sm text-muted-foreground ${wrapText}`}>{description}</p>
      ) : null}
    </header>
  );
}
