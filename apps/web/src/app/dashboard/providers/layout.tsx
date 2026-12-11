import AreaMessages from '@/components/i18n/AreaMessages';

export default function ProvidersLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/providers">{children}</AreaMessages>;
}
