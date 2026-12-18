'use client';

// shadcn/ui's AlertDialog (Radix), adapted: the house btn-* classes in place
// of shadcn's Button, colours from the @theme tokens in globals.css.
import * as React from 'react';
import * as AlertDialogPrimitive from '@radix-ui/react-alert-dialog';

import { cn } from '@/lib/utils';

const AlertDialog = AlertDialogPrimitive.Root;
const AlertDialogTrigger = AlertDialogPrimitive.Trigger;
const AlertDialogPortal = AlertDialogPrimitive.Portal;

function AlertDialogOverlay({ className, ...props }: React.ComponentProps<typeof AlertDialogPrimitive.Overlay>) {
  return (
    <AlertDialogPrimitive.Overlay
      className={cn('fixed inset-0 z-50 bg-text/30 animate-fade-in', className)}
      {...props}
    />
  );
}

function resolveOpener(): HTMLElement | null {
  let el = document.activeElement as HTMLElement | null;
  const menu = el?.closest<HTMLElement>('[role=menu]');
  if (menu?.id) el = document.querySelector<HTMLElement>(`[aria-controls="${CSS.escape(menu.id)}"]`) ?? el;
  return el && el !== document.body ? el : null;
}

function clamp(value: number, min: number, max: number): number {
  return Math.min(Math.max(value, min), max);
}

function useTriggerOriginRef<T extends HTMLElement>() {
  return React.useCallback((node: T | null) => {
    if (!node) return;
    const opener = resolveOpener();
    if (opener && !node.contains(opener)) {
      const box = node.getBoundingClientRect();
      const trigger = opener.getBoundingClientRect();
      if (box.width > 0 && box.height > 0 && (trigger.width > 0 || trigger.height > 0)) {
        const ox = clamp(trigger.left + trigger.width / 2 - box.left, -80, box.width + 80);
        const oy = clamp(trigger.top + trigger.height / 2 - box.top, -80, box.height + 80);
        node.style.transformOrigin = `${ox}px ${oy}px`;
        return;
      }
    }
    node.style.transformOrigin = 'center';
  }, []);
}

function AlertDialogContent({
  className,
  ref,
  ...props
}: React.ComponentProps<typeof AlertDialogPrimitive.Content>) {
  const originRef = useTriggerOriginRef<HTMLDivElement>();
  const contentRef = React.useRef<HTMLDivElement>(null);
  React.useImperativeHandle(ref, () => contentRef.current as HTMLDivElement);
  const setRef = React.useCallback(
    (node: HTMLDivElement | null) => {
      contentRef.current = node;
      originRef(node);
    },
    [originRef],
  );
  return (
    <AlertDialogPortal>
      <AlertDialogOverlay />
      <AlertDialogPrimitive.Content
        ref={setRef}
        className={cn(
          'fixed left-1/2 top-1/2 z-50 grid w-[calc(100%-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 gap-4',
          'rounded-lg border border-border bg-surface p-6 text-text shadow-overlay animate-dialog-in',
          className,
        )}
        {...props}
      />
    </AlertDialogPortal>
  );
}

function AlertDialogHeader({ className, ...props }: React.ComponentProps<'div'>) {
  return <div className={cn('flex flex-col gap-2', className)} {...props} />;
}

function AlertDialogFooter({ className, ...props }: React.ComponentProps<'div'>) {
  return <div className={cn('flex flex-col-reverse gap-2 sm:flex-row sm:justify-end', className)} {...props} />;
}

function AlertDialogTitle({ className, ...props }: React.ComponentProps<typeof AlertDialogPrimitive.Title>) {
  return <AlertDialogPrimitive.Title className={cn('text-base font-semibold', className)} {...props} />;
}

function AlertDialogDescription({ className, ...props }: React.ComponentProps<typeof AlertDialogPrimitive.Description>) {
  return <AlertDialogPrimitive.Description className={cn('text-sm text-text-muted', className)} {...props} />;
}

function AlertDialogAction({ className, ...props }: React.ComponentProps<typeof AlertDialogPrimitive.Action>) {
  // The btn-* classes are ours, so tailwind-merge can't pick between them:
  // a className replaces btn-primary instead of joining it.
  return <AlertDialogPrimitive.Action className={className ?? 'btn-primary'} {...props} />;
}

function AlertDialogCancel({ className, ...props }: React.ComponentProps<typeof AlertDialogPrimitive.Cancel>) {
  return <AlertDialogPrimitive.Cancel className={cn('btn-secondary', className)} {...props} />;
}

export {
  AlertDialog,
  AlertDialogTrigger,
  AlertDialogContent,
  AlertDialogHeader,
  AlertDialogFooter,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogAction,
  AlertDialogCancel,
};
