/** Thin token-styled wrappers over Radix popover, dropdown menu and tooltip. */
import * as DropdownMenu from '@radix-ui/react-dropdown-menu';
import * as Popover from '@radix-ui/react-popover';
import * as Tooltip from '@radix-ui/react-tooltip';
import { forwardRef, useRef, useState, type ComponentPropsWithoutRef, type ReactNode } from 'react';

import { cn } from '../../lib/cn';

const panel =
  'z-50 rounded-md border border-hairline bg-surface text-ink shadow-overlay outline-none ' +
  'data-[state=open]:animate-pop-in data-[state=closed]:animate-fade-out';

export const PopoverRoot = Popover.Root;
export const PopoverTrigger = Popover.Trigger;
export const PopoverClose = Popover.Close;

export const PopoverContent = forwardRef<
  HTMLDivElement,
  ComponentPropsWithoutRef<typeof Popover.Content>
>(function PopoverContent({ className, sideOffset = 8, align = 'end', ...props }, ref) {
  return (
    <Popover.Portal>
      <Popover.Content
        ref={ref}
        sideOffset={sideOffset}
        align={align}
        collisionPadding={12}
        className={cn(panel, 'w-[min(92vw,360px)]', className)}
        {...props}
      />
    </Popover.Portal>
  );
});

export const MenuRoot = DropdownMenu.Root;
export const MenuTrigger = DropdownMenu.Trigger;
export const MenuLabel = DropdownMenu.Label;

export const MenuContent = forwardRef<
  HTMLDivElement,
  ComponentPropsWithoutRef<typeof DropdownMenu.Content>
>(function MenuContent({ className, sideOffset = 8, align = 'end', ...props }, ref) {
  return (
    <DropdownMenu.Portal>
      <DropdownMenu.Content
        ref={ref}
        sideOffset={sideOffset}
        align={align}
        collisionPadding={12}
        className={cn(panel, 'min-w-56 p-1.5', className)}
        {...props}
      />
    </DropdownMenu.Portal>
  );
});

export const MenuItem = forwardRef<
  HTMLDivElement,
  ComponentPropsWithoutRef<typeof DropdownMenu.Item>
>(function MenuItem({ className, ...props }, ref) {
  return (
    <DropdownMenu.Item
      ref={ref}
      className={cn(
        'flex h-9 cursor-default items-center gap-2.5 rounded-xs px-2.5 text-body-sm outline-none select-none',
        'data-[highlighted]:bg-surface-2 data-[disabled]:opacity-50 [&_svg]:size-4 [&_svg]:text-ink-muted',
        className,
      )}
      {...props}
    />
  );
});

export function MenuSeparator() {
  return <DropdownMenu.Separator className="my-1.5 h-px bg-hairline" />;
}

export const MenuRadioGroup = DropdownMenu.RadioGroup;
export const MenuRadioItem = forwardRef<
  HTMLDivElement,
  ComponentPropsWithoutRef<typeof DropdownMenu.RadioItem>
>(function MenuRadioItem({ className, children, ...props }, ref) {
  return (
    <DropdownMenu.RadioItem
      ref={ref}
      className={cn(
        'flex h-9 cursor-default items-center gap-2.5 rounded-xs px-2.5 text-body-sm outline-none select-none',
        'data-[highlighted]:bg-surface-2 data-[state=checked]:text-accent-text [&_svg]:size-4',
        className,
      )}
      {...props}
    >
      {children}
    </DropdownMenu.RadioItem>
  );
});

export const TooltipProvider = Tooltip.Provider;

/** Supplementary text on hover/focus. Never the only place essential information lives. */
export function Hint({
  content,
  children,
  side = 'top',
}: {
  content: ReactNode;
  children: ReactNode;
  side?: 'top' | 'bottom' | 'left' | 'right';
}) {
  return (
    <Tooltip.Root>
      <Tooltip.Trigger asChild>{children}</Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content
          side={side}
          sideOffset={6}
          className="z-50 max-w-64 rounded-xs bg-ink px-2 py-1 text-caption text-paper data-[state=delayed-open]:animate-fade-in"
        >
          {content}
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

/** The full text of a truncated one-line element, on hover or focus, only when it is cut off. */
export function TruncatedHint({ content, children }: { content: ReactNode; children: ReactNode }) {
  const ref = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const isCut = () => ref.current !== null && ref.current.scrollWidth > ref.current.clientWidth;
  return (
    <Tooltip.Root open={open} onOpenChange={(next) => setOpen(next && isCut())}>
      <Tooltip.Trigger asChild ref={ref}>
        {children}
      </Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content
          side="top"
          align="start"
          sideOffset={6}
          collisionPadding={12}
          className="z-50 max-w-72 rounded-xs bg-ink px-2 py-1 text-caption break-words text-paper data-[state=delayed-open]:animate-fade-in"
        >
          {content}
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  );
}

export function Kbd({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <kbd
      className={cn(
        'num inline-flex h-5 min-w-5 items-center justify-center rounded-xs border border-hairline bg-surface-2 px-1 font-mono text-caption text-ink-muted',
        className,
      )}
    >
      {children}
    </kbd>
  );
}
