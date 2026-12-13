import * as Dialog from '@radix-ui/react-dialog';
import { X } from 'lucide-react';
import { useRef, type ReactNode } from 'react';

import { cn } from '../../lib/cn';
import { Button } from './button';

interface OverlayProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: ReactNode;
  description?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  className?: string;
  /** `alertdialog` for confirmations that interrupt the user (Modal only). */
  role?: 'dialog' | 'alertdialog';
  /** Override where focus lands on open (e.g. the safe choice in a destructive confirm). */
  onOpenAutoFocus?: (event: Event) => void;
}

const scrim =
  'fixed inset-0 z-40 bg-scrim data-[state=open]:animate-fade-in data-[state=closed]:animate-fade-out';

/**
 * Gives the focus back to whatever had it when the overlay opened. Radix does this only for a
 * Dialog.Trigger, and these overlays are opened by state. If that element is gone (a closed menu,
 * a removed row) Radix's default applies.
 */
function useReturnFocus(onOpenAutoFocus?: (event: Event) => void) {
  const opener = useRef<Element | null>(null);
  return {
    onOpenAutoFocus: (event: Event) => {
      opener.current = document.activeElement;
      onOpenAutoFocus?.(event);
    },
    onCloseAutoFocus: (event: Event) => {
      const element = opener.current;
      if (!(element instanceof HTMLElement) || !element.isConnected) return;
      if (element === document.body) return;
      event.preventDefault();
      element.focus();
    },
  };
}

/**
 * Slide-over panel: from the right on desktop, a bottom sheet below 640px. Focus is trapped,
 * Esc and the scrim close it, and focus returns to the trigger.
 */
export function SlideOver({
  open,
  onOpenChange,
  title,
  description,
  children,
  footer,
  className,
}: OverlayProps) {
  const returnFocus = useReturnFocus();
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className={scrim} />
        <Dialog.Content
          {...returnFocus}
          className={cn(
            'fixed z-50 flex flex-col bg-surface shadow-overlay outline-none',
            'inset-x-0 bottom-0 max-h-[92dvh] rounded-t-lg data-[state=open]:animate-sheet-up',
            'sm:inset-y-0 sm:right-0 sm:left-auto sm:max-h-none sm:w-[440px] sm:rounded-none sm:rounded-l-lg sm:data-[state=open]:animate-sheet-in',
            'data-[state=closed]:animate-fade-out',
            className,
          )}
        >
          <header className="flex items-start justify-between gap-4 border-b border-hairline px-6 py-5">
            <div>
              <Dialog.Title className="font-display text-h2">{title}</Dialog.Title>
              {description ? (
                <Dialog.Description className="mt-1 text-body-sm text-ink-muted">
                  {description}
                </Dialog.Description>
              ) : (
                <Dialog.Description className="sr-only">{title}</Dialog.Description>
              )}
            </div>
            <Dialog.Close asChild>
              <Button variant="quiet" size="icon-sm" aria-label="Close">
                <X />
              </Button>
            </Dialog.Close>
          </header>
          <div className="flex-1 overflow-y-auto px-6 py-5">{children}</div>
          {footer ? <footer className="border-t border-hairline px-6 py-4">{footer}</footer> : null}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

/** Centred dialog for confirmations and short forms. */
export function Modal({
  open,
  onOpenChange,
  title,
  description,
  children,
  footer,
  className,
  role = 'dialog',
  onOpenAutoFocus,
}: OverlayProps) {
  const returnFocus = useReturnFocus(onOpenAutoFocus);
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className={scrim} />
        <Dialog.Content
          role={role}
          {...returnFocus}
          className={cn(
            'fixed top-1/2 left-1/2 z-50 w-[min(92vw,480px)] -translate-x-1/2 -translate-y-1/2 rounded-lg bg-surface p-6 shadow-overlay outline-none',
            'data-[state=open]:animate-fade-in data-[state=closed]:animate-fade-out',
            className,
          )}
        >
          <Dialog.Title className="font-display text-h2">{title}</Dialog.Title>
          {description ? (
            <Dialog.Description className="mt-1 text-body-sm text-ink-muted">
              {description}
            </Dialog.Description>
          ) : (
            <Dialog.Description className="sr-only">{title}</Dialog.Description>
          )}
          <div className="mt-4">{children}</div>
          {footer ? <div className="mt-6 flex justify-end gap-2">{footer}</div> : null}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
