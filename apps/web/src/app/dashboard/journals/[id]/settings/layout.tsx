import AreaMessages from '@/components/i18n/AreaMessages';

export default function JournalSettingsLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/journals/[id]/settings">{children}</AreaMessages>;
}
