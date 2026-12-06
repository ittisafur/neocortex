import { Link } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import { homeSections } from "@/components/layout/nav";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export function HomePage() {
  return (
    <div className="space-y-8">
      <header className="reveal">
        <p className="text-[0.7rem] font-semibold uppercase tracking-[0.14em] text-accent">
          Dashboard
        </p>
        <h1 className="font-display mt-1 text-3xl font-semibold tracking-tight text-ink">
          Neocortex
        </h1>
        <p className="mt-2 max-w-xl text-sm text-ink/55">
          Neocortex — a GTM for freelancers and small agencies: knowledge, leads, voice, and insights in one place.
        </p>
      </header>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {homeSections.map((section, index) => {
          const Icon = section.icon;
          return (
            <Link
              key={section.href}
              to={section.href}
              className={`reveal reveal-delay-${Math.min(index + 1, 4)} group block transition-transform hover:-translate-y-0.5`}
            >
              <Card className="h-full transition-colors group-hover:border-accent/50">
                <CardHeader>
                  <div className="mb-1 flex size-9 items-center justify-center bg-accent/10 text-accent">
                    <Icon className="size-4" />
                  </div>
                  <CardTitle className="flex items-center justify-between gap-2 text-base">
                    {section.title}
                    <ArrowRight className="size-4 opacity-0 transition-opacity group-hover:opacity-60" />
                  </CardTitle>
                  <CardDescription>{section.description}</CardDescription>
                </CardHeader>
                <CardContent className="pt-0">
                  <span className="text-xs font-medium text-accent">Open section</span>
                </CardContent>
              </Card>
            </Link>
          );
        })}
      </div>
    </div>
  );
}
