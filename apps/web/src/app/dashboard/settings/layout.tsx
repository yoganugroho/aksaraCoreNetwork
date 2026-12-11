import AreaMessages from '@/components/i18n/AreaMessages';

export default function SettingsLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/settings">{children}</AreaMessages>;
}
