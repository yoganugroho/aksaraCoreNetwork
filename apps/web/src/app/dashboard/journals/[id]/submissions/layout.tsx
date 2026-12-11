import AreaMessages from '@/components/i18n/AreaMessages';

export default function JournalSubmissionsLayout({ children }: { children: React.ReactNode }) {
  return <AreaMessages area="dashboard/journals/[id]/submissions">{children}</AreaMessages>;
}
