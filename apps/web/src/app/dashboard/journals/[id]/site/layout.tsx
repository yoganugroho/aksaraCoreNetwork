import AreaMessages from '@/components/i18n/AreaMessages';

export default function SiteSettingsLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/journals/[id]/site">{children}</AreaMessages>;
}
