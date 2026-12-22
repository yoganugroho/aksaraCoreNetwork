'use client';

import { useTranslations } from 'next-intl';
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import type { ConfirmOptions } from './ConfirmDialog';

/** The dialog ConfirmProvider opens. A file of its own, so Radix loads with
 * the first question instead of with every dashboard page. */
export default function ConfirmDialogView({ options, onClose }: { options: ConfirmOptions; onClose: (ok: boolean) => void }) {
  const t = useTranslations('common');
  return (
    <AlertDialog open onOpenChange={(open) => { if (!open) onClose(false); }}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{options.title}</AlertDialogTitle>
          {options.description && <AlertDialogDescription>{options.description}</AlertDialogDescription>}
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>{t('back')}</AlertDialogCancel>
          <AlertDialogAction className={options.danger ? 'btn-danger' : undefined} onClick={() => onClose(true)}>
            {options.confirmLabel ?? t('confirm')}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
