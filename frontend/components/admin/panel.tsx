import { useId, type ReactNode } from "react";

import { cn } from "@/lib/utils";

/** One dashboard card: a small heading, an optional aside (legend, note) and the content. */
export function Panel({
  title,
  aside,
  className,
  children,
}: {
  title: string;
  aside?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  const id = useId();
  return (
    <section
      aria-labelledby={id}
      className={cn("flex min-w-0 flex-col rounded-tile border border-line bg-white p-4 md:p-5", className)}
    >
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <h2 id={id} className="text-footnote font-semibold text-ink-2">
          {title}
        </h2>
        {aside}
      </div>
      {children}
    </section>
  );
}

export const NO_ORDERS = "No orders in this period.";

/** The empty state inside a panel. */
export function EmptyState({ children = NO_ORDERS, className }: { children?: ReactNode; className?: string }) {
  return (
    <p className={cn("flex flex-1 items-center justify-center py-8 text-center text-footnote text-muted", className)}>
      {children}
    </p>
  );
}
