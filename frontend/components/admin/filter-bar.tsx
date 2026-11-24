"use client";

import { Check, ChevronDown } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef } from "react";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { adminHref, RANGE_LABELS, RANGES, type Range } from "@/lib/admin-params";
import type { CategoryShare } from "@/lib/types";
import { cn } from "@/lib/utils";

type Props = { categories: CategoryShare[]; category: string | null; range: Range };

const pill =
  "inline-flex h-8 items-center rounded-pill px-3.5 text-footnote whitespace-nowrap transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/40";

/**
 * Category pills and the range menu. Every choice is a link: the URL is the state,
 * and the server renders the new snapshot.
 */
export function FilterBar({ categories, category, range }: Props) {
  const choices = [{ slug: null, title: "All" }, ...categories];
  const nav = useRef<HTMLElement>(null);

  // On a phone the pills scroll sideways: bring the chosen one into view.
  useEffect(() => {
    const strip = nav.current;
    const chosen = strip?.querySelector<HTMLElement>('[aria-current="page"]');
    if (!strip || !chosen || strip.scrollWidth <= strip.clientWidth) return;
    strip.scrollLeft = chosen.offsetLeft - (strip.clientWidth - chosen.offsetWidth) / 2;
  }, [category]);

  return (
    <div className="flex items-center gap-3 py-4 md:py-5">
      <nav
        ref={nav}
        aria-label="Category"
        className="relative -my-1 min-w-0 flex-1 overflow-x-auto py-1 [scrollbar-width:none] max-md:-ml-4 max-md:pl-4 max-md:mask-r-from-85% md:overflow-visible [&::-webkit-scrollbar]:hidden"
      >
        <ul className="flex gap-1.5 max-md:pr-6 md:flex-wrap">
          {choices.map(({ slug, title }) => {
            const on = slug === category;
            return (
              <li key={slug ?? "all"} className="shrink-0">
                <Link
                  href={adminHref({ category: slug, range })}
                  scroll={false}
                  aria-current={on ? "page" : undefined}
                  className={cn(
                    pill,
                    on ? "bg-ink text-white" : "bg-surface text-ink-2 hover:bg-surface-hover hover:text-ink",
                  )}
                >
                  {title}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>

      <DropdownMenu modal={false}>
        <DropdownMenuTrigger
          aria-label={`Date range: ${RANGE_LABELS[range]}`}
          className={cn(
            pill,
            "shrink-0 gap-1.5 self-start border border-input bg-white text-ink hover:bg-surface data-[state=open]:bg-surface",
          )}
        >
          {RANGE_LABELS[range]}
          <ChevronDown aria-hidden="true" className="size-3.5 text-muted" />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="w-auto min-w-44 p-1.5">
          {RANGES.map((option) => (
            <DropdownMenuItem key={option} asChild className="justify-between py-2 text-callout">
              <Link
                href={adminHref({ category, range: option })}
                scroll={false}
                aria-current={option === range ? "page" : undefined}
              >
                {RANGE_LABELS[option]}
                {option === range ? <Check aria-hidden="true" className="text-accent" /> : null}
              </Link>
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
