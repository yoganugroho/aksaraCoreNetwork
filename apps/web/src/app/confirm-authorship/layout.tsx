import AreaMessages from '@/components/i18n/AreaMessages';

export default function ConfirmAuthorshipLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="confirm-authorship">{children}</AreaMessages>;
}
