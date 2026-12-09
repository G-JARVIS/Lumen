import * as TabsPrimitive from '@radix-ui/react-tabs';
import { forwardRef, type ComponentPropsWithoutRef } from 'react';

import { cn } from '../../lib/cn';

/** Underlined tabs (Radix: arrow keys move between tabs, Home/End jump, panels are labelled). */
export const Tabs = TabsPrimitive.Root;

export const TabsList = forwardRef<
  HTMLDivElement,
  ComponentPropsWithoutRef<typeof TabsPrimitive.List>
>(function TabsList({ className, ...props }, ref) {
  return (
    <TabsPrimitive.List
      ref={ref}
      className={cn(
        'flex gap-1 overflow-x-auto border-b border-hairline [scrollbar-width:none]',
        className,
      )}
      {...props}
    />
  );
});

export const TabsTrigger = forwardRef<
  HTMLButtonElement,
  ComponentPropsWithoutRef<typeof TabsPrimitive.Trigger>
>(function TabsTrigger({ className, ...props }, ref) {
  return (
    <TabsPrimitive.Trigger
      ref={ref}
      className={cn(
        // Selection uses the marigold bar (interactive chrome), never a data colour.
        'relative -mb-px inline-flex h-10 shrink-0 items-center gap-2 whitespace-nowrap px-3 text-body-sm font-medium text-ink-muted',
        'hover:text-ink data-[state=active]:text-ink',
        'after:absolute after:inset-x-2 after:bottom-0 after:h-0.5 after:rounded-full after:bg-accent after:opacity-0',
        'data-[state=active]:after:opacity-100 focus-visible:outline-offset-[-2px]',
        '[&_svg]:size-4',
        className,
      )}
      {...props}
    />
  );
});

export const TabsContent = forwardRef<
  HTMLDivElement,
  ComponentPropsWithoutRef<typeof TabsPrimitive.Content>
>(function TabsContent({ className, ...props }, ref) {
  return (
    <TabsPrimitive.Content
      ref={ref}
      className={cn('pt-5 data-[state=active]:animate-fade-in', className)}
      {...props}
    />
  );
});
