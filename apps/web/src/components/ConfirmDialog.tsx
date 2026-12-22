'use client';

import { createContext, useCallback, useContext, useRef, useState } from 'react';
import dynamic from 'next/dynamic';

const ConfirmDialogView = dynamic(() => import('./ConfirmDialogView'), { ssr: false });

export type ConfirmOptions = {
  title: string;
  description?: string;
  confirmLabel?: string;
  /** A destructive action: the confirm button is red. */
  danger?: boolean;
};

type Confirm = (options: ConfirmOptions) => Promise<boolean>;

const ConfirmContext = createContext<Confirm | null>(null);

/** `await confirm({ title })` in place of `window.confirm(title)`: true when
 * the user confirms, false on Cancel, Escape or a click outside. */
export function useConfirm(): Confirm {
  const confirm = useContext(ConfirmContext);
  if (!confirm) throw new Error('useConfirm needs a <ConfirmProvider> above it');
  return confirm;
}

export function ConfirmProvider({ children }: { children: React.ReactNode }) {
  const [options, setOptions] = useState<ConfirmOptions | null>(null);
  const resolve = useRef<((ok: boolean) => void) | null>(null);

  const confirm = useCallback<Confirm>((next) => {
    resolve.current?.(false);
    setOptions(next);
    return new Promise((r) => { resolve.current = r; });
  }, []);

  const close = (ok: boolean) => {
    resolve.current?.(ok);
    resolve.current = null;
    setOptions(null);
  };

  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      {options && <ConfirmDialogView options={options} onClose={close} />}
    </ConfirmContext.Provider>
  );
}
