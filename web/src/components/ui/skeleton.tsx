import * as React from "react";
import { cn } from "@/lib/utils";

export interface SkeletonProps extends React.HTMLAttributes<HTMLDivElement> {}

function Skeleton({ className, ...props }: SkeletonProps) {
  return (
    <div className={cn("animate-pulse rounded-none bg-ink/10", className)} {...props} />
  );
}

export interface PanelSkeletonProps {
  className?: string;
  lines?: number;
}

function PanelSkeleton({ className, lines = 4 }: PanelSkeletonProps) {
  return (
    <section className={cn("border border-border bg-card p-4", className)}>
      <Skeleton className="h-5 w-28" />
      <div className="mt-4 space-y-2">
        {Array.from({ length: lines }, (_, i) => (
          <Skeleton
            key={i}
            className={cn("h-3", i === lines - 1 ? "w-2/3" : "w-full")}
          />
        ))}
      </div>
    </section>
  );
}

export interface ListSkeletonProps {
  rows?: number;
  className?: string;
}

function ListSkeleton({ rows = 5, className }: ListSkeletonProps) {
  return (
    <div className={cn("border border-border bg-card p-4", className)}>
      <div className="space-y-3">
        {Array.from({ length: rows }, (_, i) => (
          <Skeleton key={i} className="h-4 w-full" />
        ))}
      </div>
    </div>
  );
}

export interface DetailGridSkeletonProps {
  className?: string;
}

function DetailGridSkeleton({ className }: DetailGridSkeletonProps) {
  return (
    <div className={cn("grid grid-cols-2 gap-4", className)}>
      {Array.from({ length: 4 }, (_, i) => (
        <PanelSkeleton key={i} />
      ))}
    </div>
  );
}

export { Skeleton, PanelSkeleton, ListSkeleton, DetailGridSkeleton };
